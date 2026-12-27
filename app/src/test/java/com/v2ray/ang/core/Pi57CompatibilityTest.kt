package com.v2ray.ang.core

import com.google.gson.JsonParser
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import org.junit.Test

class Pi57CompatibilityTest {
    @Test fun legacyVlessPreservesUserAndStream() {
        val out = JsonParser.parseString("""{"protocol":"vless","settings":{"vnext":[{"address":"example.org","port":443,"users":[{"id":"test","encryption":"none"}]}]},"streamSettings":{"security":"tls"}}""").asJsonObject
        upgradeLegacyOutbound(out)
        val settings = out.getAsJsonObject("settings")
        check(!settings.has("vnext") && settings["address"].asString == "example.org")
        check(settings["id"].asString == "test" && settings["port"].asInt == 443)
        check(settings["encryption"].asString == "none")
        check(out.getAsJsonObject("streamSettings")["security"].asString == "tls")
        val copy = out.deepCopy()
        upgradeLegacyOutbound(out)
        check(copy == out)
    }

    @Test fun multipleAccountsAreNotSilentlyDropped() {
        val out = JsonParser.parseString("""{"protocol":"vless","settings":{"vnext":[{"users":[{"id":"a"},{"id":"b"}]}]}}""").asJsonObject
        val copy = out.deepCopy()
        upgradeLegacyOutbound(out)
        check(copy == out)
    }

    @Test fun stunFirstAndSameSourcePort() {
        val host = InetAddress.getByName("127.0.0.1")
        fun receive(socket: DatagramSocket) = DatagramPacket(ByteArray(2048), 2048).also { socket.receive(it) }
        DatagramSocket(0, host).use { server ->
            DatagramSocket().use { client ->
                client.soTimeout = 3000
                server.soTimeout = 3000
                StunH3Relay(host.hostAddress!!, server.localPort).use { relay ->
                    val payload = ByteArray(1250) { it.toByte() }
                    client.send(DatagramPacket(payload, payload.size, host, relay.localPort))
                    val first = receive(server)
                    check(first.length == 20 && first.data[4] == 0x21.toByte())
                    server.send(first)
                    val next = receive(server)
                    check(first.socketAddress == next.socketAddress)
                    check(next.data.copyOf(next.length).contentEquals(payload))
                    server.send(next)
                    check(receive(client).length == payload.size)
                }
            }
        }
    }
}
