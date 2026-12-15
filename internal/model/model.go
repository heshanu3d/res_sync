package model

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"gopkg.in/yaml.v3"
)

type Item struct {
	ID        string   `json:"id" yaml:"id"`
	Name      string   `json:"name" yaml:"name"`
	Type      string   `json:"type" yaml:"type"`
	Path      string   `json:"-" yaml:"path"`
	Whitelist []string `json:"whitelist,omitempty" yaml:"whitelist,omitempty"`
	Blacklist []string `json:"blacklist,omitempty" yaml:"blacklist,omitempty"`
}

func CompilePatterns(whitelist, blacklist []string) ([]*regexp.Regexp, []*regexp.Regexp, error) {
	compile := func(kind string, patterns []string) ([]*regexp.Regexp, error) {
		result := make([]*regexp.Regexp, 0, len(patterns))
		for _, pattern := range patterns {
			if strings.TrimSpace(pattern) == "" {
				return nil, fmt.Errorf("%s contains an empty pattern", kind)
			}
			compiled, err := regexp.Compile(pattern)
			if err != nil {
				return nil, fmt.Errorf("invalid %s pattern %q: %w", kind, pattern, err)
			}
			result = append(result, compiled)
		}
		return result, nil
	}
	white, err := compile("whitelist", whitelist)
	if err != nil {
		return nil, nil, err
	}
	black, err := compile("blacklist", blacklist)
	if err != nil {
		return nil, nil, err
	}
	return white, black, nil
}

// Keep legacy conflicting configurations readable so the server UI can fix
// them and unrelated domains and client updates remain available.
func ValidateFilterMode(whitelist, blacklist []string) error {
	if len(whitelist) > 0 && len(blacklist) > 0 {
		return fmt.Errorf("白名单和黑名单不能同时生效，请在 server 选择一种筛选模式")
	}
	return nil
}

type Domain struct {
	ID             string `json:"id" yaml:"id"`
	Name           string `json:"name" yaml:"name"`
	Enabled        bool   `json:"enabled" yaml:"enabled"`
	Direction      string `json:"direction" yaml:"direction"`
	GroupID        string `json:"group_id,omitempty" yaml:"group_id,omitempty"`
	Items          []Item `json:"items" yaml:"items"`
	Revision       string `json:"revision,omitempty" yaml:"-"`
	UpdatedAt      string `json:"updated_at,omitempty" yaml:"-"`
	ScannedAt      string `json:"scanned_at,omitempty" yaml:"-"`
	ScanStatus     string `json:"scan_status,omitempty" yaml:"-"`
	UploadToken    string `json:"upload_token,omitempty" yaml:"-"`
	UploadRevision string `json:"upload_revision,omitempty" yaml:"-"`
}
type Group struct {
	ID   string `json:"id" yaml:"id"`
	Name string `json:"name" yaml:"name"`
}
type Domains struct {
	Groups  []Group  `json:"groups,omitempty" yaml:"groups,omitempty"`
	Domains []Domain `json:"domains" yaml:"domains"`
}

func LoadDomains(path string) (Domains, error) {
	var ds Domains
	b, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return ds, nil
	}
	if err != nil {
		return ds, err
	}
	if err = yaml.Unmarshal(b, &ds); err != nil {
		return ds, err
	}
	return ds, Validate(ds)
}
func Validate(ds Domains) error {
	ids := map[string]bool{}
	for _, d := range ds.Domains {
		if d.ID == "" || ids[d.ID] {
			return fmt.Errorf("invalid or duplicate domain ID %q", d.ID)
		}
		ids[d.ID] = true
		if d.Direction != "download" && d.Direction != "both" {
			return fmt.Errorf("invalid direction for %s", d.ID)
		}
		itemIDs := map[string]bool{}
		for i, item := range d.Items {
			if item.ID == "" || itemIDs[item.ID] {
				return fmt.Errorf("invalid or duplicate item ID %q", item.ID)
			}
			itemIDs[item.ID] = true
			if item.Type != "file" && item.Type != "directory" {
				return fmt.Errorf("invalid item type %q", item.Type)
			}
			if item.Type != "directory" && (len(item.Whitelist) != 0 || len(item.Blacklist) != 0) {
				return fmt.Errorf("filters require a directory item: %s", item.Name)
			}
			if _, _, err := CompilePatterns(item.Whitelist, item.Blacklist); err != nil {
				return fmt.Errorf("item %s: %w", item.Name, err)
			}
			if !filepath.IsAbs(item.Path) {
				return fmt.Errorf("path must be absolute: %s", item.Path)
			}
			for _, other := range d.Items[:i] {
				if Overlap(item.Path, other.Path) {
					return fmt.Errorf("overlapping paths: %s and %s", item.Path, other.Path)
				}
			}
		}
	}
	return nil
}
func Overlap(a, b string) bool {
	a, _ = filepath.Abs(a)
	b, _ = filepath.Abs(b)
	a = strings.ToLower(filepath.Clean(a))
	b = strings.ToLower(filepath.Clean(b))
	return a == b || strings.HasPrefix(a, b+string(os.PathSeparator)) || strings.HasPrefix(b, a+string(os.PathSeparator))
}
func (ds Domains) Find(id string) (Domain, error) {
	for _, d := range ds.Domains {
		if d.ID == id && d.Enabled {
			return d, nil
		}
	}
	return Domain{}, fmt.Errorf("domain not found or disabled: %s", id)
}
func (d Domain) FindItem(id string) (Item, error) {
	for _, item := range d.Items {
		if item.ID == id {
			return item, nil
		}
	}
	return Item{}, fmt.Errorf("item not found: %s", id)
}
