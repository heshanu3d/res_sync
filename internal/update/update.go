package update

import (
	"fmt"
	"os"
	"strings"

	"gopkg.in/yaml.v3"
)

type Package struct {
	Version string `yaml:"version" json:"version"`
	SHA256  string `yaml:"sha256" json:"sha256"`
	Size    int64  `yaml:"size" json:"size"`
	Notes   string `yaml:"notes,omitempty" json:"notes,omitempty"`
	Path    string `yaml:"path" json:"-"`
}
type Manifest struct {
	Core *Package `yaml:"core" json:"core"`
	UI   *Package `yaml:"ui" json:"ui"`
}

func Load(path string) (Manifest, error) {
	var m Manifest
	if path == "" {
		return m, nil
	}
	b, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return m, nil
	}
	if err != nil {
		return m, err
	}
	if err = yaml.Unmarshal(b, &m); err != nil {
		return m, err
	}
	for _, p := range []*Package{m.Core, m.UI} {
		if p != nil && (p.Version == "" || p.Path == "" || len(p.SHA256) != 64 || strings.ContainsAny(p.Version, "\r\n")) {
			return m, fmt.Errorf("invalid update package metadata")
		}
	}
	return m, nil
}
func (m Manifest) Package(name string) *Package {
	switch name {
	case "core":
		return m.Core
	case "ui":
		return m.UI
	}
	return nil
}
