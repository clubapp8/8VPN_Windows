// Command fxcore runs the Firefox VPN core headless, as a child process of the 8 VPN app.
//
// It is built inside the upstream core's module (the workflow copies this folder to
// core/cmd/fxcore), because the core keeps its packages under internal/.
//
// What it does:
//   - applies the few settings 8 VPN controls (listen address, location, transport, IP version),
//   - runs the service with a private, token-protected API on a free loopback port,
//   - prints "FXCORE_READY <host:port>" on standard output once that API answers,
//   - stops on SIGTERM, or when its standard input ends (the app died), so no orphan stays behind.
//
// The log goes to standard error, which the app reads.
package main

import (
	_ "embed"
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/armanlife/arman-vpn-client/core/internal/config"
	"github.com/armanlife/arman-vpn-client/core/internal/logx"
	"github.com/armanlife/arman-vpn-client/core/internal/service"
)

// Root CAs the upstream servers chain to that older Android system stores lack.
//
//go:embed extra-roots.pem
var extraRoots []byte

const (
	// Android's updatable store (Android 10+), then the system one, then the roots the user added.
	apexCerts   = "/apex/com.android.conscrypt/cacerts"
	systemCerts = "/system/etc/security/cacerts"
	userCerts   = "/data/misc/keychain/certs-added"
)

// useAndroidRoots points Go's certificate checks at the roots Android trusts, plus extraRoots.
// A static Linux binary finds no roots on Android by itself. Go reads these variables once,
// at the first verification, so this runs first.
func useAndroidRoots(dataDir string) {
	if _, err := os.Stat(systemCerts); err != nil {
		return // not Android
	}
	file := filepath.Join(dataDir, "extra-roots.pem")
	if err := os.WriteFile(file, extraRoots, 0o600); err != nil {
		return
	}
	store := systemCerts
	if _, err := os.Stat(apexCerts); err == nil {
		store = apexCerts
	}
	_ = os.Setenv("SSL_CERT_DIR", strings.Join([]string{store, userCerts}, ":"))
	_ = os.Setenv("SSL_CERT_FILE", file)
}

func main() {
	dataDir := flag.String("data-dir", "", "data folder (required)")
	listen := flag.String("listen", "127.0.0.1:1819", "local SOCKS5 / HTTP proxy address")
	country := flag.String("country", "", `location: "" recommended, "fastest", or a country code`)
	transport := flag.String("transport", "h2", "h2 (HTTP/2), h3 (HTTP/3) or h1")
	ipVersion := flag.String("ip-version", "auto", "auto, dual, ipv6_first, ipv4 or ipv6")
	upstream := flag.String("upstream", "", "host:port of a local SOCKS5 proxy (Aether) that carries every connection to Mozilla")
	off := flag.Bool("off", false, "account and location management only: the proxy stays off")
	verbose := flag.Bool("verbose", false, "log more")
	flag.Parse()

	if strings.TrimSpace(*dataDir) == "" {
		fmt.Fprintln(os.Stderr, "fxcore: -data-dir is required")
		os.Exit(2)
	}
	if err := run(*dataDir, *listen, *country, *transport, *ipVersion, *upstream, *off, *verbose); err != nil {
		fmt.Fprintf(os.Stderr, "fxcore: %v\n", err)
		os.Exit(1)
	}
}

// dropStaleUpstream repairs a config.json left by an earlier run. The app starts this core in
// several ways (alone, behind Aether, or only to manage accounts behind a live tunnel), and the
// upstream proxy of one run must not leak into the next: an upstream that is empty for this run,
// or that is this core's own listen address, makes the config invalid and the core would then
// refuse to start on every try. The file is cleaned before the core's own loader reads it.
func dropStaleUpstream(path, listen, upstream string) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var root map[string]any
	if err := dec.Decode(&root); err != nil || root == nil {
		return
	}
	network, ok := root["network"].(map[string]any)
	if !ok {
		return
	}
	cur, _ := network["upstream_proxy"].(string)
	cur = strings.TrimSpace(cur)
	if cur == "" || (upstream != "" && cur != strings.TrimSpace(listen)) {
		return
	}
	network["upstream_proxy"] = ""
	if _, has := network["upstream_proxy_enabled"]; has {
		network["upstream_proxy_enabled"] = false
	}
	out, err := json.MarshalIndent(root, "", "  ")
	if err != nil {
		return
	}
	tmp := path + ".tmp"
	if os.WriteFile(tmp, out, 0o600) == nil {
		_ = os.Rename(tmp, path)
	}
}

// freeLoopback returns a loopback address with a free port.
func freeLoopback() string {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return "127.0.0.1:1825"
	}
	defer l.Close()
	return l.Addr().String()
}

func run(dataDir, listen, country, transport, ipVersion, upstream string, off, verbose bool) error {
	// Account management behind a live tunnel is started with the tunnel's own exit as upstream, and
	// that exit can be the very port this core was told to listen on. The core refuses an upstream
	// that is its own proxy, so it listens elsewhere then (with -off its proxy stays closed anyway).
	if upstream != "" && strings.TrimSpace(upstream) == strings.TrimSpace(listen) {
		listen = freeLoopback()
	}
	paths, err := service.ResolveDataPaths(dataDir)
	if err != nil {
		return err
	}
	useAndroidRoots(paths.Dir)
	logx.SetOutput(os.Stderr)

	dropStaleUpstream(paths.Config, listen, upstream)

	// The settings the app owns are written before the service reads the file.
	cfg, _, err := config.Load(paths.Config)
	if err != nil {
		return err
	}
	cfg.Proxy.Listen = listen
	cfg.Proxy.Country = strings.TrimSpace(country)
	cfg.Proxy.Server = "" // an exact server would override the chosen location
	cfg.Proxy.Transport = transport
	cfg.Proxy.IPVersion = ipVersion
	cfg.Proxy.IdleSleep = 0 // the phone keeps the connection to Mozilla open while it is on
	cfg.Network.WarpEnabled = false
	// Chained behind Aether: every connection to Mozilla goes through Aether's local SOCKS5 port.
	// A SOCKS5 proxy carries TCP only, so HTTP/3 cannot be used then.
	cfg.Network.UpstreamProxyEnabled = upstream != ""
	if upstream != "" {
		cfg.Network.UpstreamProxyType = config.UpstreamSOCKS5
		cfg.Network.UpstreamProxy = upstream
		cfg.Network.UpstreamProxyUsername = ""
		cfg.Network.UpstreamProxyPassword = ""
		if cfg.Proxy.Transport == "h3" {
			cfg.Proxy.Transport = "h2"
		}
	} else {
		// No upstream in this run: forget the one an earlier run saved.
		cfg.Network.UpstreamProxy = ""
		cfg.Network.UpstreamProxyUsername = ""
		cfg.Network.UpstreamProxyPassword = ""
	}
	cfg.Routing.Enabled = false
	cfg.SystemProxy.Mode = config.SystemProxyClear
	if err := config.Save(paths.Config, cfg); err != nil {
		return err
	}

	d, err := service.NewDaemon(paths, verbose)
	if err != nil {
		return err
	}
	// The phone's apps can all reach loopback: the API answers only to the token in the data folder.
	d.UsePrivateDashboard()
	if off {
		d.Off()
	}

	// Stop on SIGTERM / Ctrl+C, and when the app closes our standard input (it died).
	stop := make(chan struct{}, 1)
	signals := make(chan os.Signal, 1)
	signal.Notify(signals, os.Interrupt, syscall.SIGTERM)
	go func() {
		<-signals
		stop <- struct{}{}
	}()
	go func() {
		_, _ = io.Copy(io.Discard, os.Stdin)
		stop <- struct{}{}
	}()
	go func() {
		<-stop
		logx.Info("stopping")
		d.Shutdown()
	}()

	// Tell the app where the API is, and start connecting.
	go func() {
		for i := 0; i < 200; i++ { // up to 20 s
			if addr := d.PrivateDashboardAddress(); addr != "" {
				if !off {
					d.Connect()
				}
				fmt.Printf("FXCORE_READY %s\n", addr)
				return
			}
			time.Sleep(100 * time.Millisecond)
		}
		fmt.Fprintln(os.Stderr, "fxcore: the API did not come up")
	}()

	return d.Run()
}
