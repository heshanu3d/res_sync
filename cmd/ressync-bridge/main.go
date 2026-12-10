package main

import (
	"flag"
	"fmt"
	"github.com/heshanu3d/res_sync/internal/bridge"
	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/security"
	"os"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
func run() error {
	f := flag.NewFlagSet("ressync-bridge", flag.ContinueOnError)
	path := f.String("config", "", "YAML config file")
	fingerprint := f.Bool("fingerprint", false, "print certificate fingerprint")
	if err := f.Parse(os.Args[1:]); err != nil {
		return err
	}
	var cfg config.Bridge
	if err := config.Read(*path, &cfg); err != nil {
		return err
	}
	if *fingerprint {
		if err := security.EnsureCertificate(cfg.CertFile, cfg.KeyFile); err != nil {
			return err
		}
		fp, err := security.FingerprintFile(cfg.CertFile)
		if err == nil {
			fmt.Println(fp)
		}
		return err
	}
	return bridge.Run(cfg)
}
