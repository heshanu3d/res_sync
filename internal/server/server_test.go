package server

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/heshanu3d/res_sync/internal/client"
	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/model"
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
