package config

import (
	"fmt"
	"os"
	"path/filepath"

	"gopkg.in/yaml.v3"
)

type Server struct {
	Listen              string `yaml:"listen"`
	Port                int    `yaml:"port"`
	Secret              string `yaml:"secret"`
	DomainsFile         string `yaml:"domains_file"`
	CertFile            string `yaml:"cert_file"`
	KeyFile             string `yaml:"key_file"`
	BridgeAddress       string `yaml:"bridge_address"`
	BridgeSecret        string `yaml:"bridge_secret"`
	BridgeFingerprint   string `yaml:"bridge_fingerprint"`
	UpdatesFile         string `yaml:"updates_file"`
	ScanIntervalMinutes int    `yaml:"scan_interval_minutes"`
	ConfigPath          string `yaml:"-"`
}
type Bridge struct {
	ServerListen string `yaml:"server_listen"`
	ClientListen string `yaml:"client_listen"`
	Secret       string `yaml:"secret"`
	CertFile     string `yaml:"cert_file"`
	KeyFile      string `yaml:"key_file"`
}
type Client struct {
	Address           string                       `yaml:"address"`
	Secret            string                       `yaml:"secret"`
	Fingerprint       string                       `yaml:"fingerprint"`
	Mode              string                       `yaml:"mode"`
	BridgeSecret      string                       `yaml:"bridge_secret"`
	BridgeFingerprint string                       `yaml:"bridge_fingerprint"`
	Mappings          map[string]map[string]string `yaml:"mappings"`
	PendingUploads    map[string]string            `yaml:"pending_uploads"`
}

func Read(path string, out any) error {
	b, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	if err := yaml.Unmarshal(b, out); err != nil {
		return fmt.Errorf("read %s: %w", path, err)
	}
	return nil
}
func Write(path string, value any) error {
	b, err := yaml.Marshal(value)
	if err != nil {
		return err
	}
	if err = os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".ressync-config-*")
	if err != nil {
		return err
	}
	tmp := f.Name()
	defer os.Remove(tmp)
	if err = f.Chmod(0600); err == nil {
		_, err = f.Write(b)
	}
	if e := f.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	return os.Rename(tmp, path)
}
