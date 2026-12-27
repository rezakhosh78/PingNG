package masqueclient

import (
	"context"
	"crypto/tls"
	"github.com/quic-go/quic-go"
	"net"
	"testing"
	"time"
)

func TestOpenerBeforeQUIC(t *testing.T) {
	for _, host := range []string{"127.0.0.1", "::1"} {
		for _, enabled := range []bool{false, true} {
			listener, err := net.ListenUDP("udp", &net.UDPAddr{IP: net.ParseIP(host)})
			if err != nil {
				t.Fatal(err)
			}
			defer listener.Close()
			ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
			defer cancel()
			done := make(chan struct{})
			go func() {
				defer close(done)
				ConnectTunnelWithOpener(ctx, &tls.Config{ServerName: "example.org", NextProtos: []string{"h3"}}, &quic.Config{EnableDatagrams: true}, "https://example.org", listener.LocalAddr(), false, enabled)
			}()
			listener.SetReadDeadline(time.Now().Add(time.Second))
			buf := make([]byte, 2048)
			n, addr, err := listener.ReadFromUDP(buf)
			if err != nil {
				t.Fatal(err)
			}
			if enabled {
				if n != 20 || string(buf[:8]) != "\x00\x01\x00\x00\x21\x12\xa4\x42" {
					t.Fatal("missing STUN")
				}
				var next *net.UDPAddr
				n, next, err = listener.ReadFromUDP(buf)
				if err != nil || addr.String() != next.String() {
					t.Fatal("source changed", err)
				}
			}
			if n < 1200 || buf[0]&0xc0 != 0xc0 {
				t.Fatal("missing QUIC Initial", n)
			}
			cancel()
			<-done
		}
	}
}
