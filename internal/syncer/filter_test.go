package syncer

import (
	"context"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"testing"

	"github.com/heshanu3d/res_sync/internal/model"
)

func TestFilteredScan(t *testing.T) {
	root := t.TempDir()
	for _, name := range []string{"save/hero.d2s", "save/private/secret.d2s", "save/cache.tmp", "other/hero.D2S", "other/ignore.txt"} {
		p := filepath.Join(root, filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(p), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(name), 0600); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.MkdirAll(filepath.Join(root, "save", "empty"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(root, "unselected-empty"), 0700); err != nil {
		t.Fatal(err)
	}
	item := model.Item{ID: "item", Type: "directory", Path: root,
		Whitelist: []string{`^save$`, `(?i)\.d2s$`}}
	want := []string{"", "other", "other/hero.D2S", "save", "save/cache.tmp", "save/empty", "save/hero.d2s", "save/private", "save/private/secret.d2s"}
	for _, scan := range []func(context.Context, []model.Item, bool) (Manifest, error){Scan, ScanMetadata} {
		m, err := scan(context.Background(), []model.Item{item}, false)
		if err != nil {
			t.Fatal(err)
		}
		got := make([]string, 0, len(m.Entries))
		for _, entry := range m.Entries {
			got = append(got, entry.Rel)
		}
		sort.Strings(got)
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("filtered entries = %#v, want %#v", got, want)
		}
	}
	item.Whitelist = nil
	item.Blacklist = []string{`^save$`}
	m, err := Scan(context.Background(), []model.Item{item}, false)
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range m.Entries {
		if e.Rel == "save" || len(e.Rel) > 5 && e.Rel[:5] == "save/" {
			t.Fatalf("blacklisted subtree included: %q", e.Rel)
		}
	}
	item.Whitelist, item.Blacklist = nil, nil
	m, err = Scan(context.Background(), []model.Item{item}, false)
	if err != nil {
		t.Fatal(err)
	}
	if len(m.Entries) != 11 {
		t.Fatalf("unfiltered scan got %d entries, want 11", len(m.Entries))
	}
}

func TestFilterValidation(t *testing.T) {
	for _, pattern := range []string{"[", "(?=foo)", ""} {
		if _, err := NewFilter(model.Item{Whitelist: []string{pattern}}); err == nil {
			t.Fatalf("accepted invalid pattern %q", pattern)
		}
	}
	if _, err := NewFilter(model.Item{Whitelist: []string{`^allowed$`}, Blacklist: []string{`^allowed/private$`}}); err == nil {
		t.Fatal("accepted simultaneous whitelist and blacklist")
	}
	f, err := NewFilter(model.Item{Whitelist: []string{`^allowed$`}})
	if err != nil {
		t.Fatal(err)
	}
	for rel, want := range map[string]bool{"allowed": true, "allowed/x.txt": true, "allowed/private": true, "allowed/private/x.txt": true, "other/x.txt": false} {
		if got := f.Allowed(rel); got != want {
			t.Errorf("Allowed(%q) = %v, want %v", rel, got, want)
		}
	}
	f, err = NewFilter(model.Item{Blacklist: []string{`^allowed/private$`}})
	if err != nil {
		t.Fatal(err)
	}
	for rel, want := range map[string]bool{"allowed": true, "allowed/x.txt": true, "allowed/private": false, "allowed/private/x.txt": false, "other/x.txt": true} {
		if got := f.Allowed(rel); got != want {
			t.Errorf("blacklist Allowed(%q) = %v, want %v", rel, got, want)
		}
	}
}
