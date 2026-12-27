package com.v2ray.ang.core

import java.io.Closeable
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketAddress
import java.nio.ByteBuffer
import java.security.SecureRandom
import kotlin.concurrent.thread

/** One usque process per relay. Keep STUN and QUIC on the same upstream UDP socket. */
internal class StunH3Relay(host: String, port: Int) : Closeable {
    private val destination = InetSocketAddress(InetAddress.getByName(host), port)
    private val local = DatagramSocket(0, InetAddress.getByName("127.0.0.1"))
    private val remote = try {
        DatagramSocket().also { socket ->
            try {
                socket.connect(destination)
            } catch (e: Exception) {
                socket.close()
                throw e
            }
        }
    } catch (e: Exception) {
        local.close()
        throw e
    }
    val localPort = local.localPort
    @Volatile private var client: SocketAddress? = null

    init {
        pump(local) { packet ->
            if (client != packet.socketAddress) {
                val id = ByteArray(12).also { SecureRandom().nextBytes(it) }
                val request = ByteBuffer.allocate(20).putInt(0x00010000).putInt(0x2112A442).put(id).array()
                remote.send(DatagramPacket(request, request.size, destination))
                client = packet.socketAddress
            }
            packet.socketAddress = destination
            remote.send(packet)
        }
        pump(remote) { packet ->
            // Ignore STUN responses, which carry the magic cookie at offset 4.
            if (packet.length >= 20 && packet.data[0].toInt() and 0xc0 == 0 &&
                ByteBuffer.wrap(packet.data).getInt(4) == 0x2112A442) return@pump
            packet.socketAddress = client ?: return@pump
            local.send(packet)
        }
    }

    private fun pump(socket: DatagramSocket, forward: (DatagramPacket) -> Unit) {
        thread(isDaemon = true, name = "PingNG-STUN-H3") {
            val packet = DatagramPacket(ByteArray(65535), 65535)
            try {
                while (!socket.isClosed) {
                    packet.length = packet.data.size
                    socket.receive(packet)
                    forward(packet)
                }
            } catch (_: IOException) {
                // Both receive loops terminate when the process exits.
            } finally {
                close()
            }
        }
    }

    override fun close() {
        local.close()
        remote.close()
    }
}
