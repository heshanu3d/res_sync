package client

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"crypto/tls"
	"github.com/heshanu3d/res_sync/internal/activity"
	"github.com/heshanu3d/res_sync/internal/bridge"
	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/model"
	"github.com/heshanu3d/res_sync/internal/security"
	"github.com/heshanu3d/res_sync/internal/syncer"
	"github.com/heshanu3d/res_sync/internal/update"
	"net"
)

type Client struct {
	cfg  config.Client
	http *http.Client
	base string
}

func (c *Client) Updates(ctx context.Context) (update.Manifest, error) {
	res, err := c.request(ctx, "GET", "/api/updates", nil, nil, nil)
	if err != nil {
		return update.Manifest{}, err
	}
	defer res.Body.Close()
	var m update.Manifest
	err = json.NewDecoder(res.Body).Decode(&m)
	return m, err
}
func (c *Client) DownloadUpdate(ctx context.Context, component, output, expected string, report Reporter) error {
	m, err := c.Updates(ctx)
	if err != nil {
		return err
	}
	p := m.Package(component)
	if p == nil {
		return fmt.Errorf("no %s update package", component)
	}
	if expected == "" || p.SHA256 != expected {
		return fmt.Errorf("update package changed since the version check")
	}
	res, err := c.request(ctx, "GET", "/api/update-file", url.Values{"component": {component}}, nil, nil)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	var done int64
	report(Event{Phase: "transfer", Current: component, TotalBytes: p.Size})
	err = syncer.Receive(ctx, output, res.Body, p.SHA256, p.Size, time.Now().UnixNano(), func(n int64) {
		done += n
		report(Event{Phase: "transfer", Current: component, Bytes: done, TotalBytes: p.Size})
	})
	if err == nil {
		report(Event{Phase: "done", Current: component, Bytes: done, TotalBytes: p.Size})
	}
	return err
}

type Event struct {
	Phase            string   `json:"phase"`
	Message          string   `json:"message,omitempty"`
	Current          string   `json:"current,omitempty"`
	Bytes            int64    `json:"bytes,omitempty"`
	TotalBytes       int64    `json:"total_bytes,omitempty"`
	Files            int      `json:"files,omitempty"`
	TotalFiles       int      `json:"total_files,omitempty"`
	Skipped          []string `json:"skipped,omitempty"`
	StartRevision    string   `json:"start_revision,omitempty"`
	StartScanStatus  string   `json:"start_scan_status,omitempty"`
	StartUploadToken string   `json:"start_upload_token,omitempty"`
	CurrentRevision  string   `json:"current_revision,omitempty"`
	ScanStatus       string   `json:"scan_status,omitempty"`
	UploadToken      string   `json:"upload_token,omitempty"`
	ScanError        string   `json:"scan_error,omitempty"`
}
type Reporter func(Event)

func New(cfg config.Client) (*Client, error) {
	if cfg.Address == "" || cfg.Secret == "" {
		return nil, fmt.Errorf("server address and secret are required")
	}
	tlsCfg, err := security.PinTLS(cfg.Fingerprint)
	if err != nil {
		return nil, err
	}
	if cfg.Mode != "" && cfg.Mode != "direct" && cfg.Mode != "bridge" {
		return nil, fmt.Errorf("unsupported connection mode: %s", cfg.Mode)
	}
	base := cfg.Address
	if !strings.Contains(base, "://") {
		base = "https://" + base
	}
	u, err := url.Parse(base)
	if err != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || (u.Path != "" && u.Path != "/") {
		return nil, fmt.Errorf("invalid server address")
	}
	transport := &http.Transport{TLSClientConfig: tlsCfg, ResponseHeaderTimeout: 0}
	if cfg.Mode == "bridge" {
		transport.DialTLSContext = func(ctx context.Context, network, addr string) (net.Conn, error) {
			outer, err := bridge.DialClient(ctx, addr, cfg.BridgeFingerprint, cfg.BridgeSecret)
			if err != nil {
				return nil, err
			}
			inner := tls.Client(outer, tlsCfg.Clone())
			if err = inner.HandshakeContext(ctx); err != nil {
				outer.Close()
				return nil, err
			}
			return inner, nil
		}
	}
	return &Client{cfg: cfg, http: &http.Client{Transport: transport, Timeout: 0}, base: strings.TrimRight(base, "/")}, nil
}
func (c *Client) request(ctx context.Context, method, path string, q url.Values, body io.Reader, headers map[string]string) (*http.Response, error) {
	u := c.base + path
	if len(q) > 0 {
		u += "?" + q.Encode()
	}
	r, err := http.NewRequestWithContext(ctx, method, u, body)
	if err != nil {
		return nil, err
	}
	r.Header.Set("Authorization", "Bearer "+c.cfg.Secret)
	r.Header.Set("X-ResSync-Filter-Version", "1")
	if hostname, e := os.Hostname(); e == nil {
		r.Header.Set("X-ResSync-Client", base64.RawURLEncoding.EncodeToString([]byte(hostname)))
	}
	for k, v := range headers {
		r.Header.Set(k, v)
	}
	res, err := c.http.Do(r)
	if err != nil {
		return nil, err
	}
	if res.StatusCode < 200 || res.StatusCode >= 300 {
		defer res.Body.Close()
		var v struct {
			Error string `json:"error"`
		}
		_ = json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(&v)
		return nil, fmt.Errorf("server: %s (HTTP %d)", v.Error, res.StatusCode)
	}
	return res, nil
}
func (c *Client) Domains(ctx context.Context) (model.Domains, error) {
	return c.domains(ctx, false)
}
func (c *Client) RequestScan(ctx context.Context, domainID, token string) error {
	b, err := json.Marshal(map[string]string{"token": token})
	if err != nil {
		return err
	}
	res, err := c.request(ctx, "POST", "/api/domain-scan", url.Values{"domain": {domainID}}, bytes.NewReader(b), nil)
	if err == nil {
		res.Body.Close()
	}
	return err
}
func (c *Client) domains(ctx context.Context, internal bool) (model.Domains, error) {
	headers := map[string]string{}
	if internal {
		headers["X-ResSync-Request"] = "internal"
	}
	res, err := c.request(ctx, "GET", "/api/domains", nil, nil, headers)
	if err != nil {
		return model.Domains{}, err
	}
	defer res.Body.Close()
	var d model.Domains
	err = json.NewDecoder(res.Body).Decode(&d)
	return d, err
}
func (c *Client) activity(event activity.Event) {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	b, err := json.Marshal(event)
	if err != nil {
		return
	}
	res, err := c.request(ctx, "POST", "/api/activity", nil, bytes.NewReader(b), nil)
	if err == nil {
		res.Body.Close()
	}
}
func (c *Client) manifest(ctx context.Context, id string, missing, metadata bool) (syncer.Manifest, error) {
	q := url.Values{"domain": {id}}
	if missing {
		q.Set("missing", "true")
	}
	if metadata {
		q.Set("metadata", "true")
	}
	res, err := c.request(ctx, "GET", "/api/manifest", q, nil, nil)
	if err != nil {
		return syncer.Manifest{}, err
	}
	defer res.Body.Close()
	var m syncer.Manifest
	err = json.NewDecoder(res.Body).Decode(&m)
	return m, err
}
func (c *Client) Sync(ctx context.Context, domainID, direction string, report Reporter) (result error) {
	if direction != "download" && direction != "upload" {
		return fmt.Errorf("invalid direction")
	}
	report(Event{Phase: "scan", Message: "正在获取域配置"})
	ds, err := c.domains(ctx, true)
	if err != nil {
		return err
	}
	domain, err := ds.Find(domainID)
	if err != nil {
		return err
	}
	c.activity(activity.Event{Action: direction, Status: "start", Domain: domain.ID})
	var completedFiles int
	var transferredBytes int64
	defer func() {
		status := "done"
		message := ""
		if result != nil {
			status = "error"
			message = result.Error()
		}
		c.activity(activity.Event{Action: direction, Status: status, Domain: domain.ID, Message: message, Files: completedFiles, Bytes: transferredBytes})
	}()
	if len(domain.Items) == 0 {
		return fmt.Errorf("domain has no items")
	}
	if direction == "upload" && domain.Direction != "both" {
		return fmt.Errorf("domain does not permit upload")
	}
	maps := c.cfg.Mappings[domainID]
	local := make([]model.Item, 0, len(domain.Items))
	for _, item := range domain.Items {
		p := maps[item.ID]
		if !filepath.IsAbs(p) {
			return fmt.Errorf("missing or invalid local path for %s", item.Name)
		}
		item.Path = p
		local = append(local, item)
	}
	if err = model.Validate(model.Domains{Domains: []model.Domain{{ID: domain.ID, Direction: domain.Direction, Items: local}}}); err != nil {
		return err
	}
	report(Event{Phase: "scan", Message: "正在扫描并比较本地文件内容"})
	var lm syncer.Manifest
	if direction == "download" {
		lm, err = syncer.ScanMetadata(ctx, local, true)
	} else {
		lm, err = syncer.Scan(ctx, local, false)
	}
	if err != nil {
		return err
	}
	report(Event{Phase: "scan", Message: "正在扫描并比较服务器文件内容"})
	rm, err := c.manifest(ctx, domainID, direction == "upload", direction == "upload")
	if err != nil {
		return err
	}
	src, dst := rm, lm
	if direction == "upload" {
		src, dst = lm, rm
	}
	// Source hashes are needed to verify any transfer; only hash destination
	// files that have a corresponding source file of the same size.
	sources := map[string]syncer.Entry{}
	entryKey := func(e syncer.Entry) string { return e.ItemID + "\x00" + e.Rel }
	for _, e := range src.Entries {
		sources[entryKey(e)] = e
	}
	indices := []int{}
	matches := []syncer.Entry{}
	for i, e := range dst.Entries {
		if s, ok := sources[entryKey(e)]; ok && !s.Dir && !e.Dir && s.Size == e.Size {
			indices = append(indices, i)
			matches = append(matches, e)
		}
	}
	if direction == "download" {
		for j, e := range matches {
			var item model.Item
			for _, it := range local {
				if it.ID == e.ItemID {
					item = it
					break
				}
			}
			p, e2 := syncer.Resolve(item, e.Rel)
			if e2 != nil {
				return e2
			}
			hash, info, e2 := syncer.HashFile(ctx, p)
			if e2 != nil {
				return e2
			}
			dst.Entries[indices[j]].Hash = hash
			dst.Entries[indices[j]].Size = info.Size()
			dst.Entries[indices[j]].Mtime = info.ModTime().UnixNano()
		}
	} else if len(matches) > 0 {
		payload, e := json.Marshal(matches)
		if e != nil {
			return e
		}
		res, e := c.request(ctx, "POST", "/api/hashes", url.Values{"domain": {domainID}}, bytes.NewReader(payload), nil)
		if e != nil {
			return e
		}
		var result []syncer.Entry
		e = json.NewDecoder(res.Body).Decode(&result)
		res.Body.Close()
		if e != nil {
			return e
		}
		if len(result) != len(matches) {
			return fmt.Errorf("invalid hash response")
		}
		for j, e := range result {
			if entryKey(e) != entryKey(matches[j]) {
				return fmt.Errorf("invalid hash response")
			}
			dst.Entries[indices[j]] = e
		}
	}
	plan, err := syncer.Compare(src, dst)
	if err != nil {
		return err
	}
	skipped := append(lm.Skipped, rm.Skipped...)
	report(Event{Phase: "transfer", Message: "比较完成", TotalBytes: plan.TotalBytes, TotalFiles: len(plan.Files), Skipped: skipped})
	getItem := func(id string) model.Item {
		for _, it := range local {
			if it.ID == id {
				return it
			}
		}
		return model.Item{}
	}
	for _, e := range plan.Dirs {
		if err = ctx.Err(); err != nil {
			return err
		}
		it := getItem(e.ItemID)
		if direction == "download" {
			var p string
			p, err = syncer.Resolve(it, e.Rel)
			if err == nil {
				err = os.MkdirAll(p, 0700)
			}
		} else {
			filter, e2 := syncer.NewFilter(it)
			if e2 != nil {
				return e2
			}
			// Nonmatching parent directories are only scaffolding for allowed
			// descendants; Receive/MkdirAll creates them when needed.
			if !filter.Allowed(e.Rel) {
				continue
			}
			q := url.Values{"domain": {domainID}, "item": {e.ItemID}, "path": {e.Rel}}
			var res *http.Response
			res, err = c.request(ctx, "POST", "/api/mkdir", q, nil, nil)
			if err == nil {
				res.Body.Close()
			}
		}
		if err != nil {
			return err
		}
	}
	var done int64
	for i, e := range plan.Files {
		if err = ctx.Err(); err != nil {
			return err
		}
		it := getItem(e.ItemID)
		p, err := syncer.Resolve(it, e.Rel)
		if err != nil {
			return err
		}
		q := url.Values{"domain": {domainID}, "item": {e.ItemID}, "path": {e.Rel}}
		current := it.Name
		if e.Rel != "" {
			current += "/" + e.Rel
		}
		report(Event{Phase: "transfer", Current: current, Bytes: done, TotalBytes: plan.TotalBytes, Files: i, TotalFiles: len(plan.Files)})
		if direction == "download" {
			res, err := c.request(ctx, "GET", "/api/file", q, nil, nil)
			if err != nil {
				return err
			}
			err = syncer.Receive(ctx, p, res.Body, e.Hash, e.Size, e.Mtime, func(n int64) {
				done += n
				report(Event{Phase: "transfer", Current: current, Bytes: done, TotalBytes: plan.TotalBytes, Files: i, TotalFiles: len(plan.Files)})
			})
			res.Body.Close()
			if err != nil {
				return err
			}
		} else {
			f, err := os.Open(p)
			if err != nil {
				return err
			}
			st, err := f.Stat()
			if err != nil {
				f.Close()
				return err
			}
			if st.Size() != e.Size || st.ModTime().UnixNano() != e.Mtime {
				f.Close()
				return fmt.Errorf("source changed after comparison: %s", p)
			}
			reader := &progressReader{reader: f, advance: func(n int64) {
				done += n
				report(Event{Phase: "transfer", Current: current, Bytes: done, TotalBytes: plan.TotalBytes, Files: i, TotalFiles: len(plan.Files)})
			}}
			headers := map[string]string{"X-File-Size": strconv.FormatInt(e.Size, 10), "X-File-Mtime": strconv.FormatInt(e.Mtime, 10), "X-File-Sha256": e.Hash}
			res, err := c.request(ctx, "PUT", "/api/file", q, reader, headers)
			f.Close()
			if err != nil {
				return err
			}
			res.Body.Close()
		}
		completedFiles++
		transferredBytes = done
	}
	completion := Event{Phase: "done", Message: "同步完成", Bytes: done, TotalBytes: plan.TotalBytes, Files: len(plan.Files), TotalFiles: len(plan.Files), Skipped: skipped, StartRevision: domain.Revision, StartScanStatus: domain.ScanStatus, StartUploadToken: domain.UploadToken}
	if direction == "upload" {
		var token [16]byte
		if _, e := rand.Read(token[:]); e != nil {
			completion.ScanError = "无法生成上传扫描标识"
		} else {
			completion.UploadToken = hex.EncodeToString(token[:])
			scanCtx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
			if e := c.RequestScan(scanCtx, domainID, completion.UploadToken); e != nil {
				completion.ScanError = e.Error()
			}
			cancel()
		}
	} else {
		checkCtx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		if latest, e := c.domains(checkCtx, true); e == nil {
			if current, e := latest.Find(domainID); e == nil {
				completion.CurrentRevision = current.Revision
				completion.ScanStatus = current.ScanStatus
			}
		}
		cancel()
	}
	report(completion)
	return nil
}

type progressReader struct {
	reader  io.Reader
	advance func(int64)
}

func (p *progressReader) Read(b []byte) (int, error) {
	n, err := p.reader.Read(b)
	if n > 0 {
		p.advance(int64(n))
	}
	return n, err
}

func WithTimeout() (context.Context, context.CancelFunc) {
	return context.WithTimeout(context.Background(), 20*time.Second)
}
