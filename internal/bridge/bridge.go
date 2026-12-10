package bridge

import (
	"context"
	"crypto/subtle"
	"crypto/tls"
	"encoding/binary"
	"fmt"
	"io"
	"net"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/hashicorp/yamux"
	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/security"
)

// Authentication happens inside the bridge TLS connection. The inner client/server
// TLS stream is forwarded unchanged, so the relay cannot read resource data.
func authenticate(conn net.Conn, secret string) error {
	if len(secret) == 0 || len(secret) > 4096 {
		return fmt.Errorf("invalid bridge secret")
	}
	_ = conn.SetDeadline(time.Now().Add(15 * time.Second))
	defer conn.SetDeadline(time.Time{})
	if err := binary.Write(conn, binary.BigEndian, uint32(len(secret))); err != nil {
		return err
	}
	if _, err := io.WriteString(conn, secret); err != nil {
		return err
	}
	var ack [1]byte
	if _, err := io.ReadFull(conn, ack[:]); err != nil {
		return err
	}
	if ack[0] != 1 {
		return fmt.Errorf("bridge authentication failed")
	}
	return nil
}
func acceptAuth(conn net.Conn, secret string) error {
	_ = conn.SetDeadline(time.Now().Add(15 * time.Second))
	defer conn.SetDeadline(time.Time{})
	var n uint32
	if err := binary.Read(conn, binary.BigEndian, &n); err != nil {
		return err
	}
	if n == 0 || n > 4096 {
		return fmt.Errorf("invalid authentication")
	}
	v := make([]byte, n)
	if _, err := io.ReadFull(conn, v); err != nil {
		return err
	}
	if subtle.ConstantTimeCompare(v, []byte(secret)) != 1 {
		_, _ = conn.Write([]byte{0})
		return fmt.Errorf("authentication failed")
	}
	_, err := conn.Write([]byte{1})
	return err
}
func dialTLS(ctx context.Context, address, pin, secret string) (net.Conn, error) {
	cfg, err := security.PinTLS(pin)
	if err != nil {
		return nil, err
	}
	d := &tls.Dialer{NetDialer: &net.Dialer{Timeout: 15 * time.Second}, Config: cfg}
	conn, err := d.DialContext(ctx, "tcp", address)
	if err != nil {
		return nil, err
	}
	if err = authenticate(conn, secret); err != nil {
		conn.Close()
		return nil, err
	}
	return conn, nil
}
func DialClient(ctx context.Context, address, pin, secret string) (net.Conn, error) {
	return dialTLS(ctx, address, pin, secret)
}
func relay(a, b net.Conn) {
	var once sync.Once
	closeBoth := func() { once.Do(func() { _ = a.Close(); _ = b.Close() }) }
	go func() { _, _ = io.Copy(a, b); closeBoth() }()
	_, _ = io.Copy(b, a)
	closeBoth()
}

func Run(cfg config.Bridge) error {
	if cfg.Secret == "" {
		return fmt.Errorf("bridge secret required")
	}
	if err := security.EnsureCertificate(cfg.CertFile, cfg.KeyFile); err != nil {
		return err
	}
	cert, err := tls.LoadX509KeyPair(cfg.CertFile, cfg.KeyFile)
	if err != nil {
		return err
	}
	tlsCfg := &tls.Config{Certificates: []tls.Certificate{cert}, MinVersion: tls.VersionTLS12}
	serverLn, err := tls.Listen("tcp", cfg.ServerListen, tlsCfg)
	if err != nil {
		return err
	}
	defer serverLn.Close()
	clientLn, err := tls.Listen("tcp", cfg.ClientListen, tlsCfg)
	if err != nil {
		return err
	}
	defer clientLn.Close()
	fp, err := security.FingerprintFile(cfg.CertFile)
	if err != nil {
		return err
	}
	fmt.Printf("bridge server=%s client=%s SHA-256=%s\n", cfg.ServerListen, cfg.ClientListen, fp)
	var mu sync.Mutex
	var session *yamux.Session
	go func() {
		for {
			conn, e := serverLn.Accept()
			if e != nil {
				return
			}
			go func() {
				if e := acceptAuth(conn, cfg.Secret); e != nil {
					conn.Close()
					return
				}
				s, e := yamux.Client(conn, nil)
				if e != nil {
					conn.Close()
					return
				}
				mu.Lock()
				old := session
				session = s
				mu.Unlock()
				if old != nil {
					old.Close()
				}
				<-s.CloseChan()
				mu.Lock()
				if session == s {
					session = nil
				}
				mu.Unlock()
			}()
		}
	}()
	for {
		conn, e := clientLn.Accept()
		if e != nil {
			return e
		}
		go func() {
			if e := acceptAuth(conn, cfg.Secret); e != nil {
				conn.Close()
				return
			}
			mu.Lock()
			s := session
			mu.Unlock()
			if s == nil {
				conn.Close()
				return
			}
			stream, e := s.Open()
			if e != nil {
				conn.Close()
				return
			}
			relay(conn, stream)
		}()
	}
}

func Connect(ctx context.Context, cfg config.Server) error {
	if cfg.BridgeAddress == "" || cfg.BridgeSecret == "" {
		return fmt.Errorf("bridge address and secret required")
	}
	host := strings.Trim(cfg.Listen, "[]")
	if host == "" || host == "0.0.0.0" {
		host = "127.0.0.1"
	} else if host == "::" {
		host = "::1"
	}
	addr := net.JoinHostPort(host, strconv.Itoa(cfg.Port))
	for {
		if err := ctx.Err(); err != nil {
			return err
		}
		conn, err := dialTLS(ctx, cfg.BridgeAddress, cfg.BridgeFingerprint, cfg.BridgeSecret)
		if err != nil {
			fmt.Printf("bridge connection failed: %v\n", err)
		} else {
			sess, e := yamux.Server(conn, nil)
			if e == nil {
				fmt.Println("bridge connected")
				go func() { <-ctx.Done(); sess.Close() }()
				for {
					stream, e := sess.Accept()
					if e != nil {
						break
					}
					go func() {
						local, e := net.DialTimeout("tcp", addr, 10*time.Second)
						if e != nil {
							stream.Close()
							return
						}
						relay(stream, local)
					}()
				}
				sess.Close()
			} else {
				conn.Close()
			}
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(5 * time.Second):
		}
	}
}
