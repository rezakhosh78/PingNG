package com.v2ray.ang.core

import org.junit.Assert.assertEquals
import org.junit.Test

class EndpointScanCliTest {
    @Test
    fun h3DiagnosticsDistinguishSessionAndTrafficFailures() {
        assertEquals(true, EndpointScannerCli.h3Failure("PINGNG_H3_CONNECTED").contains("1.1.1.1"))
        assertEquals(true, EndpointScannerCli.h3Failure("PINGNG_H3_NO_SESSION").contains("UDP"))
    }

    @Test
    fun transportMatchesScannerAndUsque() {
        assertEquals(MasqueTransport.H2, MasqueTransport.from(null))
        assertEquals(listOf("--http2"), MasqueTransport.from(true).flags("192.0.2.1"))
        val h3 = MasqueTransport.from(false)
        assertEquals(emptyList<String>(), h3.flags("192.0.2.1"))
        assertEquals(listOf("--ipv6"), h3.flags("2001:db8::1"))
        EndpointPortScanMode.values().forEach { mode ->
            val args = buildEndpointScanArguments("scanner", h3.protocol, "account",
                EndpointScanOptions(portScanMode = mode))
            assertEquals(listOf("-p", "masque"), args.subList(2, 4))
            assertEquals(mode == EndpointPortScanMode.ALL_KNOWN_PORTS, "-full" in args)
            assertEquals(true, listOf("--port-scan-mode", mode.cliValue) in args.windowed(2))
            assertEquals(false, "-P" in args)
        }
    }

    @Test
    fun scanOptionDefaultsMatchEndpointScannerDefaults() {
        assertEquals(
            listOf(
                "--timeout-seconds", "2",
                "--parallel-jobs", "30",
                "--ip-family", "ipv4",
                "--port-scan-mode", "first-reachable",
            ),
            EndpointScanOptions().toCliArguments(),
        )
    }

    @Test
    fun legacySavedDefaultsUseThirtyWorkersButCustomJobsArePreserved() {
        assertEquals(
            30,
            endpointScanOptionsFromValues(listOf("2", "10", "IPV4", "FIRST_REACHABLE")).parallelJobs,
        )
        assertEquals(
            10,
            endpointScanOptionsFromValues(listOf("2", "10", "IPV6", "ALL_KNOWN_PORTS")).parallelJobs,
        )
    }

    @Test
    fun wireGuardScanRequiresDurableTunnelProbe() {
        val arguments = buildEndpointScanArguments(
            binaryPath = "/private/native/libendpointscanner.so",
            protocol = "wg",
            accountFilePath = "/private/account.json",
            scanOptions = EndpointScanOptions(),
        )

        assertEquals(true, "-P" in arguments)
        assertEquals(listOf("--parallel-jobs", "30"), arguments.windowed(2).first { it.first() == "--parallel-jobs" })
    }

    @Test
    fun masqueScanDoesNotAddWireGuardDurabilityProbe() {
        val arguments = buildEndpointScanArguments(
            binaryPath = "/private/native/libendpointscanner.so",
            protocol = "masque-h2",
            accountFilePath = "/private/account.json",
            scanOptions = EndpointScanOptions(),
        )

        assertEquals(false, "-P" in arguments)
        assertEquals(true, listOf("--port-scan-mode", "first-reachable") in arguments.windowed(2))
        EndpointPortScanMode.values().forEach { mode ->
            val args = buildEndpointScanArguments("scanner", "masque-h2", "account",
                EndpointScanOptions(portScanMode = mode))
            assertEquals(true, listOf("--port-scan-mode", mode.cliValue) in args.windowed(2))
        }
    }

    @Test
    fun scanOptionsBuildEndpointScannerArgumentsAndOmitMasquePortMode() {
        val options = EndpointScanOptions(
            timeoutSeconds = 7,
            parallelJobs = 18,
            ipFamily = EndpointIpFamily.IPV6,
            portScanMode = EndpointPortScanMode.ALL_KNOWN_PORTS,
        )

        assertEquals(
            listOf(
                "--timeout-seconds", "7",
                "--parallel-jobs", "18",
                "--ip-family", "ipv6",
                "--port-scan-mode", "all-known-ports",
            ),
            options.toCliArguments(),
        )
        assertEquals(
            listOf(
                "--timeout-seconds", "7",
                "--parallel-jobs", "18",
                "--ip-family", "ipv6",
            ),
            options.toCliArguments(includePortScanMode = false),
        )
    }

    @Test
    fun reportKeepsOnlyWorkingEndpointsSortedByTunnelPing() {
        val report = listOf(
            "# WARP endpoints: 2 working / 3 probed",
            "ENDPOINT               ENDPOINT PING TUN PING  LOSS   SEEN AS NODE NODE LOCATION",
            "188.114.98.58:2408     18ms          62ms      0%     DE      FRA  Frankfurt",
            "8.6.112.31:500         25ms          38ms      0%     NL      AMS  Amsterdam",
            "# 1 torn down (handshake ok, data flowed, then cut and never recovered)",
            "188.114.99.1:500      1ms           2ms       0%     DE      FRA  Frankfurt",
        )

        val candidates = EndpointScannerCli.parseWorkingReport(report)

        assertEquals(listOf("8.6.112.31:500", "188.114.98.58:2408"), candidates.map { it.endpoint })
        assertEquals(listOf(38L, 62L), candidates.map { it.latencyMs })
        assertEquals(candidates, EndpointScannerCli.decodeCandidates(EndpointScannerCli.encodeCandidates(candidates)))
    }
}
