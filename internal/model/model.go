package model

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"gopkg.in/yaml.v3"
)

type Item struct {
	ID   string `json:"id" yaml:"id"`
	Name string `json:"name" yaml:"name"`
	Type string `json:"type" yaml:"type"`
	Path string `json:"-" yaml:"path"`
}
type Group struct {
	ID   string `json:"id" yaml:"id"`
	Name string `json:"name" yaml:"name"`
}
type Domain struct {
	ID        string `json:"id" yaml:"id"`
	Name      string `json:"name" yaml:"name"`
	GroupID   string `json:"group_id,omitempty" yaml:"group_id,omitempty"`
	Enabled   bool   `json:"enabled" yaml:"enabled"`
	Direction string `json:"direction" yaml:"direction"`
	Items     []Item `json:"items" yaml:"items"`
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
