package libv2ray

import (
 "testing"
 "strings"
 "github.com/xtls/xray-core/infra/conf/serial"
)
func TestPi56ConfigCompatibility(t *testing.T) {
 cases:=map[string]string{
 "masque": `{"outbounds":[{"protocol":"masque","settings":{"address":"example.org","port":443,"remoteDNS":["1.1.1.1"]},"streamSettings":{"method":"masque","security":"tls","tlsSettings":{"alpn":["h3"],"serverName":"example.org"},"masqueSettings":{}},"mux":{"enabled":false,"concurrency":-1}}]}`,
 "vless": `{"outbounds":[{"protocol":"vless","settings":{"address":"example.org","port":443,"id":"a3482e88-686a-4a58-8126-99c9df64b7bf","encryption":"none"},"streamSettings":{"network":"ws","security":"tls","tlsSettings":{"serverName":"example.org"},"wsSettings":{"path":"/ws"}}}]}`,
 "merge": `{"outbounds":[{"protocol":"vless","settings":{"address":"example.org","port":443,"id":"a3482e88-686a-4a58-8126-99c9df64b7bf","encryption":"none"},"streamSettings":{"network":"tcp","finalmask":{"tcp":[{"type":"merge","settings":{"times":2,"delayMs":10,"maxBytes":1024}}]}}}]}`,
 "hy2": `{"outbounds":[{"protocol":"hysteria","settings":{"address":"example.org","port":443,"version":2},"streamSettings":{"network":"hysteria","security":"tls","tlsSettings":{"serverName":"example.org"},"hysteriaSettings":{"version":2,"auth":"test"},"finalmask":{"udp":[{"type":"salamander","settings":{"password":"testpassword","packetSize":"512-1200"}},{"type":"udphop","settings":{"mode":"intervallocal,intervalremote","interval":"30","remotePorts":"443,444"}}]}}}]}`,
 }
 for name,raw:=range cases {t.Run(name,func(t *testing.T){if _,err:=serial.LoadJSONConfig(strings.NewReader(raw));err!=nil{t.Fatal(err)}})}
}
