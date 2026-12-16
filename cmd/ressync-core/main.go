package main

import (
	"bufio"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"time"

	"github.com/heshanu3d/res_sync/internal/bridge"
	"github.com/heshanu3d/res_sync/internal/client"
	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/model"
	"github.com/heshanu3d/res_sync/internal/security"
	"github.com/heshanu3d/res_sync/internal/server"
)

func main() {
	if err := run(); err != nil {
		_ = json.NewEncoder(os.Stdout).Encode(map[string]string{"phase": "error", "message": err.Error()})
		os.Exit(1)
	}
}
func run() error {
	if len(os.Args) < 2 {
		return fmt.Errorf("usage: ressync-core server|domains|sync|cert")
	}
	action := os.Args[1]
	f := flag.NewFlagSet(action, flag.ContinueOnError)
	path := f.String("config", "", "configuration file")
	domain := f.String("domain", "", "domain ID")
	direction := f.String("direction", "download", "download or upload")
	cert := f.String("cert", "", "certificate path")
	key := f.String("key", "", "private key path")
	component := f.String("component", "", "update component")
	output := f.String("output", "", "download destination")
	expected := f.String("expected-sha256", "", "expected update package hash")
	if err := f.Parse(os.Args[2:]); err != nil {
		return err
	}
	switch action {
	case "validate-filters":
		var item model.Item
		if err := json.NewDecoder(os.Stdin).Decode(&item); err != nil {
			return fmt.Errorf("invalid filter data: %w", err)
		}
		if err := model.ValidateFilterMode(item.Whitelist, item.Blacklist); err != nil {
			return err
		}
		if _, _, err := model.CompilePatterns(item.Whitelist, item.Blacklist); err != nil {
			return err
		}
		return json.NewEncoder(os.Stdout).Encode(map[string]bool{"valid": true})
	case "cert":
		if err := security.EnsureCertificate(*cert, *key); err != nil {
			return err
		}
		fp, err := security.FingerprintFile(*cert)
		if err != nil {
			return err
		}
		return json.NewEncoder(os.Stdout).Encode(map[string]string{"fingerprint": fp})
	case "server":
		var cfg config.Server
		if err := config.Read(*path, &cfg); err != nil {
			return err
		}
		cfg.ConfigPath = *path
		return server.Run(cfg)
	case "bridge-connect":
		var cfg config.Server
		if err := config.Read(*path, &cfg); err != nil {
			return err
		}
		return bridge.Connect(context.Background(), cfg)
	case "domains", "sync", "updates", "download-update":
		var cfg config.Client
		if err := config.Read(*path, &cfg); err != nil {
			return err
		}
		c, err := client.New(cfg)
		if err != nil {
			return err
		}
		if action == "domains" {
			ctx, cancel := client.WithTimeout()
			defer cancel()
			for id, token := range cfg.PendingUploads {
				retryCtx, retryCancel := context.WithTimeout(ctx, 3*time.Second)
				_ = c.RequestScan(retryCtx, id, token)
				retryCancel()
			}
			ds, err := c.Domains(ctx)
			if err != nil {
				return err
			}
			return json.NewEncoder(os.Stdout).Encode(ds)
		}
		if action == "updates" {
			ctx, cancel := client.WithTimeout()
			defer cancel()
			m, err := c.Updates(ctx)
			if err != nil {
				return err
			}
			return json.NewEncoder(os.Stdout).Encode(m)
		}
		if action == "download-update" {
			if *output == "" {
				return fmt.Errorf("output is required")
			}
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			go func() {
				s := bufio.NewScanner(os.Stdin)
				for s.Scan() {
					if s.Text() == "cancel" {
						cancel()
						return
					}
				}
			}()
			enc := json.NewEncoder(os.Stdout)
			return c.DownloadUpdate(ctx, *component, *output, *expected, func(e client.Event) { _ = enc.Encode(e) })
		}
		ctx, cancel := context.WithCancel(context.Background())
		defer cancel()
		go func() {
			s := bufio.NewScanner(os.Stdin)
			for s.Scan() {
				if s.Text() == "cancel" {
					cancel()
					return
				}
			}
		}()
		enc := json.NewEncoder(os.Stdout)
		return c.Sync(ctx, *domain, *direction, func(e client.Event) { _ = enc.Encode(e) })
	default:
		return fmt.Errorf("unknown command: %s", action)
	}
}
