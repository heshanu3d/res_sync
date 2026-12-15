package server

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/heshanu3d/res_sync/internal/client"
	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/model"
	"github.com/heshanu3d/res_sync/internal/syncer"
)

func TestDownloadUploadAndPreserveExtras(t *testing.T) {
	base := t.TempDir()
	src := filepath.Join(base, "server")
	dst := filepath.Join(base, "client")
	if err := os.MkdirAll(src, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(dst, 0700); err != nil {
		t.Fatal(err)
	}
	write := func(dir, name, contents string) {
		t.Helper()
		p := filepath.Join(dir, name)
		if err := os.MkdirAll(filepath.Dir(p), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(contents), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write(src, "same-size.dat", "new")
	write(src, "nested/a.txt", "abc")
	write(dst, "same-size.dat", "old")
	write(dst, "extra.txt", "keep")
	if err := os.MkdirAll(filepath.Join(src, "empty"), 0700); err != nil {
		t.Fatal(err)
	}
	domainFile := filepath.Join(base, "domains.yaml")
	ds := model.Domains{Domains: []model.Domain{{ID: "d", Name: "test", Enabled: true, Direction: "both", Items: []model.Item{{ID: "i", Name: "folder", Type: "directory", Path: src}}}}}
	if err := config.Write(domainFile, ds); err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewTLSServer(&handler{cfg: config.Server{Secret: "secret", DomainsFile: domainFile}})
	defer ts.Close()
	sum := sha256.Sum256(ts.Certificate().Raw)
	c, err := client.New(config.Client{Address: ts.URL, Secret: "secret", Fingerprint: hex.EncodeToString(sum[:]), Mappings: map[string]map[string]string{"d": {"i": dst}}})
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	var last client.Event
	report := func(e client.Event) { last = e }
	if err = c.Sync(ctx, "d", "download", report); err != nil {
		t.Fatal(err)
	}
	if last.TotalFiles != 2 {
		t.Fatalf("downloaded %d files", last.TotalFiles)
	}
	check := func(p, want string) {
		t.Helper()
		b, e := os.ReadFile(p)
		if e != nil || string(b) != want {
			t.Fatalf("%s = %q, %v; want %q", p, b, e, want)
		}
	}
	check(filepath.Join(dst, "same-size.dat"), "new")
	check(filepath.Join(dst, "extra.txt"), "keep")
	if st, e := os.Stat(filepath.Join(dst, "empty")); e != nil || !st.IsDir() {
		t.Fatal("empty dir missing", e)
	}
	if err = c.Sync(ctx, "d", "download", report); err != nil {
		t.Fatal(err)
	}
	if last.TotalFiles != 0 {
		t.Fatal("identical files should be skipped")
	}
	write(dst, "same-size.dat", "newer")
	if err = c.Sync(ctx, "d", "upload", report); err != nil {
		t.Fatal(err)
	}
	check(filepath.Join(src, "same-size.dat"), "newer")
	check(filepath.Join(src, "extra.txt"), "keep")
}

func TestFolderFiltersApplyToBothDirectionsAndEndpoints(t *testing.T) {
	base := t.TempDir()
	src, dst := filepath.Join(base, "source"), filepath.Join(base, "target")
	write := func(root, rel, value string) {
		t.Helper()
		p := filepath.Join(root, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(value), 0600); err != nil {
			t.Fatal(err)
		}
	}
	read := func(root, rel, want string) {
		t.Helper()
		b, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(rel)))
		if err != nil || string(b) != want {
			t.Fatalf("%s = %q, %v; want %q", rel, b, err, want)
		}
	}
	for _, row := range []struct{ root, rel, value string }{
		{src, "save/hero.d2s", "server hero"}, {src, "save/private/secret.d2s", "server secret"},
		{src, "save/cache.tmp", "server cache"}, {src, "other/safe.D2S", "server safe"}, {src, "other/extra.dat", "server extra"},
		{dst, "save/hero.d2s", "client old"}, {dst, "save/private/secret.d2s", "client secret"},
		{dst, "save/cache.tmp", "client cache"}, {dst, "other/extra.dat", "client extra"},
	} {
		write(row.root, row.rel, row.value)
	}
	if err := os.MkdirAll(filepath.Join(src, "save", "empty"), 0700); err != nil {
		t.Fatal(err)
	}
	item := model.Item{ID: "i", Name: "folder", Type: "directory", Path: src, Whitelist: []string{`^save$`, `(?i)\.d2s$`}}
	ds := model.Domains{Domains: []model.Domain{{ID: "d", Enabled: true, Direction: "both", Items: []model.Item{item}}}}
	configPath := filepath.Join(base, "domains.yaml")
	if err := config.Write(configPath, ds); err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewTLSServer(&handler{cfg: config.Server{Secret: "secret", DomainsFile: configPath}})
	defer ts.Close()
	sum := sha256.Sum256(ts.Certificate().Raw)
	c, err := client.New(config.Client{Address: ts.URL, Secret: "secret", Fingerprint: hex.EncodeToString(sum[:]), Mappings: map[string]map[string]string{"d": {"i": dst}}})
	if err != nil {
		t.Fatal(err)
	}
	visible, err := c.Domains(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(visible.Domains) != 1 || len(visible.Domains[0].Items[0].Whitelist) != 2 || visible.Domains[0].Items[0].Path != "" {
		t.Fatalf("invalid public domain: %#v", visible)
	}
	if err = c.Sync(context.Background(), "d", "download", func(client.Event) {}); err != nil {
		t.Fatal(err)
	}
	read(dst, "save/hero.d2s", "server hero")
	read(dst, "other/safe.D2S", "server safe")
	read(dst, "save/private/secret.d2s", "server secret")
	read(dst, "save/cache.tmp", "server cache")
	read(dst, "other/extra.dat", "client extra")
	if st, err := os.Stat(filepath.Join(dst, "save", "empty")); err != nil || !st.IsDir() {
		t.Fatalf("allowed empty directory: %v", err)
	}
	write(dst, "save/hero.d2s", "client hero")
	write(dst, "fresh/new.d2s", "client fresh")
	write(dst, "save/private/secret.d2s", "client changed secret")
	write(dst, "save/cache.tmp", "client changed cache")
	write(dst, "other/extra.dat", "client changed extra")
	if err = c.Sync(context.Background(), "d", "upload", func(client.Event) {}); err != nil {
		t.Fatal(err)
	}
	read(src, "save/hero.d2s", "client hero")
	read(src, "fresh/new.d2s", "client fresh")
	read(src, "save/private/secret.d2s", "client changed secret")
	read(src, "save/cache.tmp", "client changed cache")
	read(src, "other/extra.dat", "server extra")
	checkRequest := func(method, path string, body []byte, capability bool, want int) {
		t.Helper()
		req, e := http.NewRequest(method, ts.URL+path, bytes.NewReader(body))
		if e != nil {
			t.Fatal(e)
		}
		req.Header.Set("Authorization", "Bearer secret")
		if capability {
			req.Header.Set("X-ResSync-Filter-Version", "1")
		}
		res, e := ts.Client().Do(req)
		if e != nil {
			t.Fatal(e)
		}
		res.Body.Close()
		if res.StatusCode != want {
			t.Fatalf("%s %s: got %d, want %d", method, path, res.StatusCode, want)
		}
	}
	checkRequest("GET", "/api/manifest?domain=d", nil, false, http.StatusUpgradeRequired)
	for _, action := range []struct{ method, path string }{
		{"GET", "/api/file?domain=d&item=i&path=other/extra.dat"},
		{"PUT", "/api/file?domain=d&item=i&path=other/extra.dat"},
		{"POST", "/api/mkdir?domain=d&item=i&path=other"},
	} {
		checkRequest(action.method, action.path, nil, true, http.StatusForbidden)
	}
	body, _ := json.Marshal([]syncer.Entry{{ItemID: "i", Rel: "other/extra.dat"}})
	checkRequest("POST", "/api/hashes?domain=d", body, true, http.StatusForbidden)
}

func TestBlacklistModeAppliesToDownloadAndUpload(t *testing.T) {
	base := t.TempDir()
	src, dst := filepath.Join(base, "source"), filepath.Join(base, "target")
	write := func(root, rel, value string) {
		t.Helper()
		p := filepath.Join(root, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(value), 0600); err != nil {
			t.Fatal(err)
		}
	}
	read := func(root, rel, want string) {
		t.Helper()
		data, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(rel)))
		if err != nil || string(data) != want {
			t.Fatalf("%s = %q, %v; want %q", rel, data, err, want)
		}
	}
	for _, r := range []struct{ root, rel, value string }{
		{src, "save/hero.d2s", "server hero"}, {src, "save/private/secret.d2s", "server secret"}, {src, "save/cache.tmp", "server cache"}, {src, "other/extra.dat", "server extra"},
		{dst, "save/hero.d2s", "client hero"}, {dst, "save/private/secret.d2s", "client secret"}, {dst, "save/cache.tmp", "client cache"}, {dst, "other/extra.dat", "client extra"},
	} {
		write(r.root, r.rel, r.value)
	}
	item := model.Item{ID: "i", Name: "folder", Type: "directory", Path: src, Blacklist: []string{`(^|/)private($|/)`, `(?i)\.tmp$`}}
	path := filepath.Join(base, "domains.yaml")
	if err := config.Write(path, model.Domains{Domains: []model.Domain{{ID: "d", Enabled: true, Direction: "both", Items: []model.Item{item}}}}); err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewTLSServer(&handler{cfg: config.Server{Secret: "secret", DomainsFile: path}})
	defer ts.Close()
	sum := sha256.Sum256(ts.Certificate().Raw)
	c, err := client.New(config.Client{Address: ts.URL, Secret: "secret", Fingerprint: hex.EncodeToString(sum[:]), Mappings: map[string]map[string]string{"d": {"i": dst}}})
	if err != nil {
		t.Fatal(err)
	}
	visible, err := c.Domains(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(visible.Domains[0].Items[0].Blacklist) != 2 || len(visible.Domains[0].Items[0].Whitelist) != 0 {
		t.Fatalf("blacklist not sent: %#v", visible)
	}
	if err = c.Sync(context.Background(), "d", "download", func(client.Event) {}); err != nil {
		t.Fatal(err)
	}
	read(dst, "save/hero.d2s", "server hero")
	read(dst, "other/extra.dat", "server extra")
	read(dst, "save/private/secret.d2s", "client secret")
	read(dst, "save/cache.tmp", "client cache")
	write(dst, "save/hero.d2s", "updated hero")
	write(dst, "other/extra.dat", "updated extra")
	write(dst, "save/private/secret.d2s", "changed secret")
	write(dst, "save/cache.tmp", "changed cache")
	if err = c.Sync(context.Background(), "d", "upload", func(client.Event) {}); err != nil {
		t.Fatal(err)
	}
	read(src, "save/hero.d2s", "updated hero")
	read(src, "other/extra.dat", "updated extra")
	read(src, "save/private/secret.d2s", "server secret")
	read(src, "save/cache.tmp", "server cache")
	for _, endpoint := range []string{"/api/file?domain=d&item=i&path=save/private/secret.d2s", "/api/file?domain=d&item=i&path=save/cache.tmp"} {
		req, _ := http.NewRequest("GET", ts.URL+endpoint, nil)
		req.Header.Set("Authorization", "Bearer secret")
		req.Header.Set("X-ResSync-Filter-Version", "1")
		res, err := ts.Client().Do(req)
		if err != nil {
			t.Fatal(err)
		}
		res.Body.Close()
		if res.StatusCode != http.StatusForbidden {
			t.Fatalf("blacklisted endpoint returned %d", res.StatusCode)
		}
	}
}

func TestLegacyConflictingFiltersBlockOnlyAffectedDomain(t *testing.T) {
	base := t.TempDir()
	source := filepath.Join(base, "source")
	if err := os.MkdirAll(source, 0700); err != nil {
		t.Fatal(err)
	}
	legacy := model.Item{ID: "i", Type: "directory", Path: source, Whitelist: []string{`^one$`}, Blacklist: []string{`^two$`}}
	free := model.Item{ID: "i", Type: "directory", Path: source}
	ds := model.Domains{Domains: []model.Domain{{ID: "legacy", Enabled: true, Direction: "both", Items: []model.Item{legacy}}, {ID: "free", Enabled: true, Direction: "both", Items: []model.Item{free}}}}
	path := filepath.Join(base, "domains.yaml")
	if err := config.Write(path, ds); err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewTLSServer(&handler{cfg: config.Server{Secret: "secret", DomainsFile: path}})
	defer ts.Close()
	for _, tc := range []struct {
		path   string
		status int
	}{
		{"/api/domains", http.StatusOK}, {"/api/updates", http.StatusOK}, {"/api/manifest?domain=free", http.StatusOK}, {"/api/manifest?domain=legacy", http.StatusConflict},
	} {
		req, _ := http.NewRequest("GET", ts.URL+tc.path, nil)
		req.Header.Set("Authorization", "Bearer secret")
		req.Header.Set("X-ResSync-Filter-Version", "1")
		res, err := ts.Client().Do(req)
		if err != nil {
			t.Fatal(err)
		}
		res.Body.Close()
		if res.StatusCode != tc.status {
			t.Fatalf("%s: got %d, want %d", tc.path, res.StatusCode, tc.status)
		}
	}
	if _, err := syncer.NewFilter(legacy); err == nil {
		t.Fatal("legacy conflicting filter was accepted for sync")
	}
}

func TestConflictIsDetectedBeforeAnyTransfer(t *testing.T) {
	base := t.TempDir()
	src := filepath.Join(base, "source")
	dst := filepath.Join(base, "destination")
	if err := os.MkdirAll(filepath.Join(src, "z"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(dst, 0700); err != nil {
		t.Fatal(err)
	}
	for _, p := range []struct{ path, value string }{{filepath.Join(src, "a"), "new"}, {filepath.Join(dst, "a"), "old"}, {filepath.Join(src, "z", "child"), "x"}, {filepath.Join(dst, "z"), "not a directory"}} {
		if err := os.WriteFile(p.path, []byte(p.value), 0600); err != nil {
			t.Fatal(err)
		}
	}
	path := filepath.Join(base, "domains.yaml")
	ds := model.Domains{Domains: []model.Domain{{ID: "d", Enabled: true, Direction: "download", Items: []model.Item{{ID: "i", Name: "folder", Type: "directory", Path: src}}}}}
	if err := config.Write(path, ds); err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewTLSServer(&handler{cfg: config.Server{Secret: "secret", DomainsFile: path}})
	defer ts.Close()
	sum := sha256.Sum256(ts.Certificate().Raw)
	c, err := client.New(config.Client{Address: ts.URL, Secret: "secret", Fingerprint: hex.EncodeToString(sum[:]), Mappings: map[string]map[string]string{"d": {"i": dst}}})
	if err != nil {
		t.Fatal(err)
	}
	if err = c.Sync(context.Background(), "d", "download", func(client.Event) {}); err == nil {
		t.Fatal("expected path type conflict")
	}
	b, err := os.ReadFile(filepath.Join(dst, "a"))
	if err != nil || string(b) != "old" {
		t.Fatalf("file changed before complete comparison: %q %v", b, err)
	}
}

func TestOverlappingPathsAcrossDomains(t *testing.T) {
	base := t.TempDir()
	src, dst := filepath.Join(base, "server"), filepath.Join(base, "client")
	for _, dir := range []string{filepath.Join(src, "nested"), filepath.Join(dst, "nested")} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	file := filepath.Join(src, "nested", "save.dat")
	if err := os.WriteFile(file, []byte("version one"), 0600); err != nil {
		t.Fatal(err)
	}
	ds := model.Domains{Domains: []model.Domain{
		{ID: "root", Enabled: true, Direction: "both", Items: []model.Item{{ID: "item", Name: "root", Type: "directory", Path: src}}},
		{ID: "same", Enabled: true, Direction: "both", Items: []model.Item{{ID: "item", Name: "same", Type: "directory", Path: src}}},
		{ID: "nested", Enabled: true, Direction: "both", Items: []model.Item{{ID: "item", Name: "nested file", Type: "file", Path: file}}},
	}}
	configPath := filepath.Join(base, "domains.yaml")
	if err := config.Write(configPath, ds); err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewTLSServer(&handler{cfg: config.Server{Secret: "secret", DomainsFile: configPath}})
	defer ts.Close()
	sum := sha256.Sum256(ts.Certificate().Raw)
	c, err := client.New(config.Client{Address: ts.URL, Secret: "secret", Fingerprint: hex.EncodeToString(sum[:]), Mappings: map[string]map[string]string{
		"root": {"item": dst}, "same": {"item": dst}, "nested": {"item": filepath.Join(dst, "nested", "save.dat")},
	}})
	if err != nil {
		t.Fatal(err)
	}
	visible, err := c.Domains(context.Background())
	if err != nil || len(visible.Domains) != 3 {
		t.Fatalf("load overlapping domains: %#v, %v", visible, err)
	}
	check := func(path, want string) {
		t.Helper()
		data, err := os.ReadFile(path)
		if err != nil || string(data) != want {
			t.Fatalf("%s = %q, %v; want %q", path, data, err, want)
		}
	}
	for _, id := range []string{"root", "same", "nested"} {
		content := "source for " + id
		if err := os.WriteFile(file, []byte(content), 0600); err != nil {
			t.Fatal(err)
		}
		if err := c.Sync(context.Background(), id, "download", func(client.Event) {}); err != nil {
			t.Fatalf("download %s: %v", id, err)
		}
		check(filepath.Join(dst, "nested", "save.dat"), content)
	}
	if err := os.WriteFile(filepath.Join(dst, "nested", "save.dat"), []byte("client edit"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := c.Sync(context.Background(), "nested", "upload", func(client.Event) {}); err != nil {
		t.Fatal(err)
	}
	check(file, "client edit")
}
