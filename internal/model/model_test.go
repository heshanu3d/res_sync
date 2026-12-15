package model

import (
	"encoding/json"
	"path/filepath"
	"strings"
	"testing"
)

func TestOverlapIsCheckedWithinEachDomain(t *testing.T) {
	base := t.TempDir()
	root := Item{ID: "root", Type: "directory", Path: base}
	for _, other := range []Item{
		{ID: "same", Type: "directory", Path: base},
		{ID: "nested", Type: "file", Path: filepath.Join(base, "nested", "save.dat")},
	} {
		across := Domains{Domains: []Domain{
			{ID: "one", Direction: "download", Items: []Item{root}},
			{ID: "two", Direction: "download", Items: []Item{other}},
		}}
		if err := Validate(across); err != nil {
			t.Errorf("overlap in separate domains should be allowed: %v", err)
		}
		within := Domains{Domains: []Domain{{ID: "one", Direction: "download", Items: []Item{root, other}}}}
		if err := Validate(within); err == nil {
			t.Errorf("overlap inside the same domain should be rejected: %s", other.Path)
		}
	}
}

func TestDirectoryFiltersValidateAndSerialize(t *testing.T) {
	root := t.TempDir()
	item := Item{ID: "item", Name: "folder", Type: "directory", Path: root, Whitelist: []string{`^saves$`}, Blacklist: []string{`(?i)\.tmp$`}}
	ds := Domains{Domains: []Domain{{ID: "d", Direction: "both", Items: []Item{item}}}}
	if err := Validate(ds); err != nil {
		t.Fatal(err)
	}
	data, err := json.Marshal(ds)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(data), `"path":`) || !strings.Contains(string(data), "whitelist") || !strings.Contains(string(data), "blacklist") {
		t.Fatalf("invalid visible domain: %s", data)
	}
	for _, bad := range []string{"[", "(?=lookahead)", ""} {
		item.Whitelist = []string{bad}
		ds.Domains[0].Items[0] = item
		if err := Validate(ds); err == nil {
			t.Fatalf("accepted invalid pattern %q", bad)
		}
	}
	item.Whitelist = []string{`^ok$`}
	item.Type = "file"
	ds.Domains[0].Items[0] = item
	if err := Validate(ds); err == nil {
		t.Fatal("accepted filters on file item")
	}
}

func TestConflictingLegacyFiltersRemainReadableButAreNotValidForSync(t *testing.T) {
	item := Item{ID: "item", Type: "directory", Path: t.TempDir(), Whitelist: []string{`^one$`}, Blacklist: []string{`^two$`}}
	ds := Domains{Domains: []Domain{{ID: "legacy", Direction: "both", Items: []Item{item}}}}
	if err := Validate(ds); err != nil {
		t.Fatalf("legacy domain must remain readable for repair: %v", err)
	}
	if err := ValidateFilterMode(item.Whitelist, item.Blacklist); err == nil {
		t.Fatal("accepted simultaneous filters")
	}
}
