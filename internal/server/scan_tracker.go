package server

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"

	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/model"
	"github.com/heshanu3d/res_sync/internal/syncer"
)

type domainScan struct {
	Fingerprint     string `yaml:"fingerprint"`
	ConfigSignature string `yaml:"config_signature"`
	Revision        string `yaml:"revision"`
	UpdatedAt       string `yaml:"updated_at"`
	ScannedAt       string `yaml:"scanned_at"`
	Status          string `yaml:"status"`
	Error           string `yaml:"error,omitempty"`
	UploadToken     string `yaml:"upload_token,omitempty"`
	UploadRevision  string `yaml:"upload_revision,omitempty"`
	PendingToken    string `yaml:"pending_token,omitempty"`
}
type scanDisk struct {
	Domains map[string]domainScan `yaml:"domains"`
}
type scanTracker struct {
	cfg      config.Server
	path     string
	mu       sync.Mutex
	states   map[string]domainScan
	queued   map[string]bool
	attempts map[string]time.Time
	queue    chan string
}

func newScanTracker(cfg config.Server) *scanTracker {
	t := &scanTracker{cfg: cfg, path: filepath.Join(filepath.Dir(cfg.DomainsFile), "domain-scan-state.yaml"), states: map[string]domainScan{}, queued: map[string]bool{}, attempts: map[string]time.Time{}, queue: make(chan string, 256)}
	var disk scanDisk
	if config.Read(t.path, &disk) == nil && disk.Domains != nil {
		t.states = disk.Domains
	}
	for id, state := range t.states {
		if state.Status == "scanning" {
			state.Status = "pending"
			t.states[id] = state
		}
	}
	return t
}
func (t *scanTracker) saveLocked() error { return config.Write(t.path, scanDisk{Domains: t.states}) }
func (t *scanTracker) state(id string) domainScan {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.states[id]
}
func (t *scanTracker) enqueue(id, token string) error {
	t.mu.Lock()
	defer t.mu.Unlock()
	state := t.states[id]
	if token != "" && (state.PendingToken == token || state.UploadToken == token) {
		return nil
	}
	if token != "" {
		state.PendingToken = token
		state.Status = "pending"
		t.states[id] = state
		if err := t.saveLocked(); err != nil {
			return err
		}
	}
	if t.queued[id] {
		return nil
	}
	select {
	case t.queue <- id:
		t.queued[id] = true
		return nil
	default:
		return fmt.Errorf("scan queue is full")
	}
}
func signature(d model.Domain) string {
	type item struct {
		ID, Type, Path string
		White, Black   []string
	}
	items := make([]item, 0, len(d.Items))
	for _, v := range d.Items {
		items = append(items, item{v.ID, v.Type, v.Path, v.Whitelist, v.Blacklist})
	}
	b, _ := json.Marshal(items)
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:])
}
func fingerprint(m syncer.Manifest) string {
	// Directory metadata changes when excluded children change; only directory
	// existence and relative name belong in the fingerprint.
	for i := range m.Entries {
		if m.Entries[i].Dir {
			m.Entries[i].Size = 0
			m.Entries[i].Mtime = 0
		}
	}
	b, _ := json.Marshal(m.Entries)
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:])
}
func newRevision() (string, error) {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(b[:]), nil
}
func (t *scanTracker) scan(id string) {
	t.mu.Lock()
	delete(t.queued, id)
	state := t.states[id]
	token := state.PendingToken
	state.Status = "scanning"
	t.states[id] = state
	t.attempts[id] = time.Now()
	_ = t.saveLocked()
	t.mu.Unlock()
	ds, err := model.LoadDomains(t.cfg.DomainsFile)
	var d model.Domain
	if err == nil {
		d, err = ds.Find(id)
	}
	var m syncer.Manifest
	if err == nil {
		m, err = syncer.ScanMetadata(context.Background(), d.Items, false)
	}
	// Do not publish a scan of a configuration which changed during traversal.
	if err == nil {
		var current model.Domains
		current, err = model.LoadDomains(t.cfg.DomainsFile)
		if err == nil {
			var now model.Domain
			now, err = current.Find(id)
			if err == nil && signature(now) != signature(d) {
				err = fmt.Errorf("domain configuration changed during scan")
			}
		}
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	state = t.states[id]
	if err != nil {
		state.Status = "error"
		state.Error = domainError(err, d.Items).Error()
		t.states[id] = state
		_ = t.saveLocked()
		return
	}
	fp := fingerprint(m)
	now := time.Now().UTC().Format(time.RFC3339Nano)
	if state.Revision == "" || state.Fingerprint != fp {
		rev, e := newRevision()
		if e != nil {
			state.Status = "error"
			state.Error = e.Error()
			t.states[id] = state
			_ = t.saveLocked()
			return
		}
		state.Revision = rev
		state.UpdatedAt = now
	}
	state.Fingerprint = fp
	state.ConfigSignature = signature(d)
	state.ScannedAt = now
	state.Status = "ready"
	state.Error = ""
	if token != "" && state.PendingToken == token {
		state.UploadToken = token
		state.UploadRevision = state.Revision
		state.PendingToken = ""
	}
	t.states[id] = state
	if e := t.saveLocked(); e != nil {
		fmt.Fprintf(os.Stderr, "save scan state: %v\n", e)
	}
}
func (t *scanTracker) interval() time.Duration {
	minutes := t.cfg.ScanIntervalMinutes
	if t.cfg.ConfigPath != "" {
		var cfg config.Server
		if config.Read(t.cfg.ConfigPath, &cfg) == nil {
			minutes = cfg.ScanIntervalMinutes
		}
	}
	if minutes <= 0 {
		minutes = 30
	}
	return time.Duration(minutes) * time.Minute
}
func (t *scanTracker) schedule(force bool) {
	ds, err := model.LoadDomains(t.cfg.DomainsFile)
	if err != nil {
		fmt.Fprintf(os.Stderr, "scan configuration: %v\n", err)
		return
	}
	for _, d := range ds.Domains {
		if !d.Enabled {
			continue
		}
		state := t.state(d.ID)
		if state.Status == "scanning" && !force {
			continue
		}
		t.mu.Lock()
		last := t.attempts[d.ID]
		t.mu.Unlock()
		retry := state.Status == "error" && time.Since(last) >= time.Minute
		changed := state.ConfigSignature != signature(d) && state.Status != "error"
		due := last.IsZero() || time.Since(last) >= t.interval()
		if force || retry || changed || (state.PendingToken != "" && state.Status != "error") || due {
			_ = t.enqueue(d.ID, "")
		}
	}
}
func (t *scanTracker) run() {
	go func() {
		for id := range t.queue {
			t.scan(id)
		}
	}()
	go func() {
		t.schedule(true)
		ticker := time.NewTicker(2 * time.Second)
		defer ticker.Stop()
		for range ticker.C {
			t.schedule(false)
		}
	}()
}
