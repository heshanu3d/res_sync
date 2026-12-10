package server

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"net"
	"net/http/httptest"
	"path/filepath"
	"testing"
	"time"

	"github.com/heshanu3d/res_sync/internal/bridge"
	"github.com/heshanu3d/res_sync/internal/client"
	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/security"
)

func freeAddress(t *testing.T) string {
	t.Helper()
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	a := l.Addr().String()
	l.Close()
	return a
}
func TestBridgeTLSAndAuthentication(t *testing.T) {
	base := t.TempDir()
	domains := filepath.Join(base, "domains.yaml")
	if err := config.Write(domains, map[string]any{"domains": []any{}}); err != nil {
		t.Fatal(err)
	}
	ts := httptest.NewTLSServer(&handler{cfg: config.Server{Secret: "inner-secret", DomainsFile: domains}})
	defer ts.Close()
	inner := sha256.Sum256(ts.Certificate().Raw)
	cert, key := filepath.Join(base, "bridge.crt"), filepath.Join(base, "bridge.key")
	if err := security.EnsureCertificate(cert, key); err != nil {
		t.Fatal(err)
	}
	pin, err := security.FingerprintFile(cert)
	if err != nil {
		t.Fatal(err)
	}
	serverAddr, clientAddr := freeAddress(t), freeAddress(t)
	go func() {
		_ = bridge.Run(config.Bridge{ServerListen: serverAddr, ClientListen: clientAddr, Secret: "bridge-secret", CertFile: cert, KeyFile: key})
	}()
	_, portStr, err := net.SplitHostPort(ts.Listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	var port int
	for _, c := range portStr {
		port = port*10 + int(c-'0')
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go func() {
		_ = bridge.Connect(ctx, config.Server{Port: port, BridgeAddress: serverAddr, BridgeSecret: "bridge-secret", BridgeFingerprint: pin})
	}()
	c, err := client.New(config.Client{Address: clientAddr, Secret: "inner-secret", Fingerprint: hex.EncodeToString(inner[:]), Mode: "bridge", BridgeSecret: "bridge-secret", BridgeFingerprint: pin})
	if err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(10 * time.Second)
	for {
		cctx, ccancel := context.WithTimeout(context.Background(), time.Second)
		_, err = c.Domains(cctx)
		ccancel()
		if err == nil {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal(err)
		}
		time.Sleep(100 * time.Millisecond)
	}
	bad, err := client.New(config.Client{Address: clientAddr, Secret: "inner-secret", Fingerprint: hex.EncodeToString(inner[:]), Mode: "bridge", BridgeSecret: "wrong", BridgeFingerprint: pin})
	if err != nil {
		t.Fatal(err)
	}
	cctx, ccancel := context.WithTimeout(context.Background(), time.Second)
	defer ccancel()
	if _, err = bad.Domains(cctx); err == nil {
		t.Fatal("wrong bridge secret accepted")
	}
}
