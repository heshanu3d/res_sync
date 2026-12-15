package server

import (
	"bufio"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/heshanu3d/res_sync/internal/activity"
	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/model"
	"github.com/heshanu3d/res_sync/internal/security"
	"github.com/heshanu3d/res_sync/internal/syncer"
	"github.com/heshanu3d/res_sync/internal/update"
)

func Run(cfg config.Server) error {
	if cfg.Secret == "" {
		return fmt.Errorf("server secret is empty")
	}
	if cfg.Listen == "" {
		cfg.Listen = "127.0.0.1"
	}
	if cfg.Port < 1 || cfg.Port > 65535 {
		return fmt.Errorf("invalid listening port")
	}
	if err := security.EnsureCertificate(cfg.CertFile, cfg.KeyFile); err != nil {
		return err
	}
	pin, err := security.FingerprintFile(cfg.CertFile)
	if err != nil {
		return err
	}
	fmt.Printf("server listening on %s:%d; certificate SHA-256: %s\n", cfg.Listen, cfg.Port, pin)
	tracker := newScanTracker(cfg)
	tracker.run()
	go func() {
		s := bufio.NewScanner(os.Stdin)
		for s.Scan() {
			if s.Text() == "scan_all" {
				tracker.schedule(true)
			}
		}
	}()
	h := &handler{cfg: cfg, tracker: tracker}
	s := &http.Server{Addr: net.JoinHostPort(cfg.Listen, strconv.Itoa(cfg.Port)), Handler: h, ReadHeaderTimeout: 15 * time.Second}
	return s.ListenAndServeTLS(cfg.CertFile, cfg.KeyFile)
}

type handler struct {
	cfg     config.Server
	emit    func(activity.Event)
	tracker *scanTracker
}

func (h *handler) log(r *http.Request, event activity.Event) {
	event.Time = time.Now().Format("2006-01-02 15:04:05")
	event.Address = r.RemoteAddr
	if b, e := base64.RawURLEncoding.DecodeString(r.Header.Get("X-ResSync-Client")); e == nil && len(b) <= 128 {
		event.Client = strings.Map(func(r rune) rune {
			if r < ' ' || r == 127 {
				return -1
			}
			return r
		}, string(b))
	}
	if h.emit != nil {
		h.emit(event)
		return
	}
	b, err := json.Marshal(event)
	if err == nil {
		fmt.Printf("RESSYNC_EVENT %s\n", b)
	}
}

func respond(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}
func fail(w http.ResponseWriter, status int, err error) {
	respond(w, status, map[string]string{"error": err.Error()})
}
func domainError(err error, items []model.Item) error {
	s := err.Error()
	for _, item := range items {
		s = strings.ReplaceAll(s, item.Path, "["+item.Name+"]")
	}
	return fmt.Errorf("%s", s)
}
func (h *handler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
	if subtle.ConstantTimeCompare([]byte(token), []byte(h.cfg.Secret)) != 1 {
		fail(w, http.StatusUnauthorized, fmt.Errorf("unauthorized"))
		return
	}
	ds, err := model.LoadDomains(h.cfg.DomainsFile)
	if err != nil {
		fmt.Fprintf(os.Stderr, "domain configuration: %v\n", err)
		fail(w, 500, fmt.Errorf("invalid server domain configuration; check server log"))
		return
	}
	if r.URL.Path == "/api/updates" && r.Method == http.MethodGet {
		m, err := update.Load(h.cfg.UpdatesFile)
		if err != nil {
			fail(w, 500, fmt.Errorf("invalid server update configuration"))
			return
		}
		respond(w, 200, m)
		return
	}
	if r.URL.Path == "/api/update-file" && r.Method == http.MethodGet {
		m, err := update.Load(h.cfg.UpdatesFile)
		if err != nil {
			fail(w, 500, fmt.Errorf("invalid server update configuration"))
			return
		}
		component := r.URL.Query().Get("component")
		p := m.Package(component)
		if p == nil {
			fail(w, 404, fmt.Errorf("update package not found"))
			return
		}
		event := activity.Event{Action: "update_file", Status: "start", Component: component, Version: p.Version}
		h.log(r, event)
		f, err := os.Open(p.Path)
		if err != nil {
			event.Status, event.Message = "error", "无法打开更新包"
			h.log(r, event)
			fail(w, 500, fmt.Errorf("cannot open update package"))
			return
		}
		defer f.Close()
		w.Header().Set("Content-Type", "application/octet-stream")
		n, copyErr := io.Copy(w, f)
		event.Bytes = n
		event.Status = "done"
		if copyErr != nil || n != p.Size {
			event.Status, event.Message = "error", "更新包发送中断或大小与配置不符"
		}
		h.log(r, event)
		return
	}
	if r.URL.Path == "/api/domains" && r.Method == http.MethodGet {
		visible := model.Domains{Groups: ds.Groups, Domains: []model.Domain{}}
		for _, d := range ds.Domains {
			if d.Enabled {
				if h.tracker != nil {
					state := h.tracker.state(d.ID)
					d.Revision, d.UpdatedAt, d.ScannedAt, d.ScanStatus, d.UploadToken = state.Revision, state.UpdatedAt, state.ScannedAt, state.Status, state.UploadToken
					d.UploadRevision = state.UploadRevision
					if d.ScanStatus == "" {
						d.ScanStatus = "pending"
					}
				}
				visible.Domains = append(visible.Domains, d)
			}
		}
		respond(w, 200, visible)
		if r.Header.Get("X-ResSync-Request") != "internal" {
			h.log(r, activity.Event{Action: "config", Status: "done"})
		}
		return
	}
	if r.URL.Path == "/api/activity" && r.Method == http.MethodPost {
		var event activity.Event
		if err = json.NewDecoder(io.LimitReader(r.Body, 8192)).Decode(&event); err != nil {
			fail(w, 400, fmt.Errorf("invalid activity"))
			return
		}
		if (event.Action != "download" && event.Action != "upload") || (event.Status != "start" && event.Status != "done" && event.Status != "error") {
			fail(w, 400, fmt.Errorf("invalid activity"))
			return
		}
		for _, d := range ds.Domains {
			if d.ID == event.Domain {
				event.Domain = d.Name
				break
			}
		}
		if len(event.Message) > 512 {
			event.Message = event.Message[:512]
		}
		event.Client = ""
		event.Address = ""
		event.Time = ""
		event.File = ""
		h.log(r, event)
		respond(w, 200, map[string]string{"status": "ok"})
		return
	}
	d, err := ds.Find(r.URL.Query().Get("domain"))
	if err != nil {
		fail(w, 404, err)
		return
	}
	if r.URL.Path == "/api/domain-scan" && r.Method == http.MethodPost {
		if h.tracker == nil {
			fail(w, 503, fmt.Errorf("scan service unavailable"))
			return
		}
		var body struct {
			Token string `json:"token"`
		}
		if err = json.NewDecoder(io.LimitReader(r.Body, 1024)).Decode(&body); err != nil || len(body.Token) != 32 {
			fail(w, 400, fmt.Errorf("invalid scan token"))
			return
		}
		if _, err = hex.DecodeString(body.Token); err != nil {
			fail(w, 400, fmt.Errorf("invalid scan token"))
			return
		}
		if err = h.tracker.enqueue(d.ID, body.Token); err != nil {
			fail(w, 500, fmt.Errorf("cannot schedule domain scan"))
			return
		}
		respond(w, 200, map[string]string{"status": "pending"})
		return
	}
	for _, item := range d.Items {
		if err := model.ValidateFilterMode(item.Whitelist, item.Blacklist); err != nil {
			fail(w, http.StatusConflict, err)
			return
		}
		if (len(item.Whitelist) > 0 || len(item.Blacklist) > 0) && r.Header.Get("X-ResSync-Filter-Version") != "1" {
			fail(w, http.StatusUpgradeRequired, fmt.Errorf("客户端通信核心不支持文件夹筛选规则，请先更新客户端后再同步"))
			return
		}
	}
	if r.URL.Path == "/api/manifest" && r.Method == http.MethodGet {
		var m syncer.Manifest
		if r.URL.Query().Get("metadata") == "true" {
			m, err = syncer.ScanMetadata(r.Context(), d.Items, r.URL.Query().Get("missing") == "true")
		} else {
			m, err = syncer.Scan(r.Context(), d.Items, r.URL.Query().Get("missing") == "true")
		}
		if err != nil {
			fail(w, 500, domainError(err, d.Items))
			return
		}
		respond(w, 200, m)
		return
	}
	if r.URL.Path == "/api/hashes" && r.Method == http.MethodPost {
		var entries []syncer.Entry
		if err = json.NewDecoder(io.LimitReader(r.Body, 64<<20)).Decode(&entries); err != nil {
			fail(w, 400, fmt.Errorf("invalid hash request"))
			return
		}
		for i := range entries {
			item, e := d.FindItem(entries[i].ItemID)
			if e != nil {
				fail(w, 400, e)
				return
			}
			filter, e := syncer.NewFilter(item)
			if e != nil || !filter.Allowed(entries[i].Rel) {
				fail(w, http.StatusForbidden, fmt.Errorf("路径被文件夹筛选规则排除"))
				return
			}
			path, e := syncer.Resolve(item, entries[i].Rel)
			if e != nil {
				fail(w, 400, domainError(e, d.Items))
				return
			}
			hash, info, e := syncer.HashFile(r.Context(), path)
			if e != nil {
				fail(w, 500, domainError(e, d.Items))
				return
			}
			entries[i].Hash = hash
			entries[i].Size = info.Size()
			entries[i].Mtime = info.ModTime().UnixNano()
		}
		respond(w, 200, entries)
		return
	}
	item, err := d.FindItem(r.URL.Query().Get("item"))
	if err != nil {
		fail(w, 404, err)
		return
	}
	p, err := syncer.Resolve(item, r.URL.Query().Get("path"))
	if err != nil {
		fail(w, 400, domainError(err, d.Items))
		return
	}
	filter, err := syncer.NewFilter(item)
	if err != nil || !filter.Allowed(r.URL.Query().Get("path")) {
		fail(w, http.StatusForbidden, fmt.Errorf("路径被文件夹筛选规则排除"))
		return
	}
	if (r.Method == http.MethodPut || r.URL.Path == "/api/mkdir") && d.Direction != "both" {
		fail(w, 403, fmt.Errorf("domain is download-only"))
		return
	}
	switch {
	case r.URL.Path == "/api/file" && r.Method == http.MethodGet:
		f, err := os.Open(p)
		if err != nil {
			fail(w, 500, domainError(err, d.Items))
			return
		}
		defer f.Close()
		info, err := f.Stat()
		if err != nil || !info.Mode().IsRegular() {
			fail(w, 400, domainError(fmt.Errorf("not a regular file: %s", p), d.Items))
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		n, copyErr := io.Copy(w, f)
		status := "done"
		if copyErr != nil {
			status = "error"
		}
		h.log(r, activity.Event{Action: "send_file", Status: status, Domain: d.Name, File: item.Name + "/" + r.URL.Query().Get("path"), Bytes: n})
	case r.URL.Path == "/api/file" && r.Method == http.MethodPut:
		size, err := strconv.ParseInt(r.Header.Get("X-File-Size"), 10, 64)
		if err != nil || size < 0 {
			fail(w, 400, fmt.Errorf("invalid file size"))
			return
		}
		mtime, err := strconv.ParseInt(r.Header.Get("X-File-Mtime"), 10, 64)
		if err != nil {
			fail(w, 400, fmt.Errorf("invalid file timestamp"))
			return
		}
		if err = syncer.Receive(r.Context(), p, io.LimitReader(r.Body, size+1), r.Header.Get("X-File-Sha256"), size, mtime, nil); err != nil {
			h.log(r, activity.Event{Action: "receive_file", Status: "error", Domain: d.Name, File: item.Name + "/" + r.URL.Query().Get("path")})
			fail(w, 500, domainError(err, d.Items))
			return
		}
		h.log(r, activity.Event{Action: "receive_file", Status: "done", Domain: d.Name, File: item.Name + "/" + r.URL.Query().Get("path"), Bytes: size})
		respond(w, 200, map[string]string{"status": "ok"})
	case r.URL.Path == "/api/mkdir" && r.Method == http.MethodPost:
		if item.Type != "directory" {
			fail(w, 400, fmt.Errorf("not a directory item"))
			return
		}
		if err = os.MkdirAll(filepath.Clean(p), 0700); err != nil {
			fail(w, 500, domainError(err, d.Items))
			return
		}
		respond(w, 200, map[string]string{"status": "ok"})
	default:
		fail(w, 404, fmt.Errorf("unknown endpoint"))
	}
}
