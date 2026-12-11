package com.v2ray.ang.core

import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.dto.entities.RulesetItem
import com.v2ray.ang.dto.entities.ensureUniqueIds
import com.v2ray.ang.enums.EConfigType
import com.v2ray.ang.fmt.CustomOutboundFmt
import com.v2ray.ang.handler.ProfileReplacement
import org.junit.Assert.*
import org.junit.Test

class Pi56UpstreamIntegrationTest {
    @Test fun customOutboundKeepsUnknownCoreFieldsAndChainTag() {
        val profile = CustomOutboundFmt.parse("""{"protocol":"vless","tag":"user","settings":{"address":"example.org","port":443,"future":{"x":true}},"streamSettings":{"future":12}}""")
        assertEquals(EConfigType.CUSTOM_OUTBOUND, profile.configType)
        val bean = requireNotNull(CustomOutboundFmt.toOutbound(profile))
        bean.tag = "proxy"
        bean.ensureSockopt().dialerProxy = "next"
        val raw = requireNotNull(CustomOutboundFmt.materialize(bean))
        assertTrue(raw.getAsJsonObject("settings").getAsJsonObject("future").get("x").asBoolean)
        assertEquals(12, raw.getAsJsonObject("streamSettings").get("future").asInt)
        assertEquals("next", raw.getAsJsonObject("streamSettings").getAsJsonObject("sockopt").get("dialerProxy").asString)
    }

    @Test fun chainNamesWithCommasRemainOneMember() {
        val profile = ProfileItem.create(EConfigType.PROXYCHAIN).apply {
            proxyChainProfiles = "first,second"
            proxyChainProfileList = listOf("name, with comma", "next")
        }
        assertEquals(listOf("name, with comma", "next"), profile.chainMemberRemarks())
        profile.proxyChainProfileList = null
        assertEquals(listOf("first", "second"), profile.chainMemberRemarks())
    }

    @Test fun retainedGroupIsKeptButReimportedGroupIsNotDuplicated() {
        val profile = ProfileItem.create(EConfigType.POLICYGROUP).apply { remarks = "my group" }
        assertEquals(listOf("old"), ProfileReplacement.findKeptGroups(mapOf("old" to profile), emptyList()))
        assertTrue(ProfileReplacement.findKeptGroups(mapOf("old" to profile), listOf(profile.copy())).isEmpty())
    }

    @Test fun importedRulesHaveUniqueIds() {
        val list = listOf(RulesetItem("same"), RulesetItem("same"), RulesetItem(""))
        assertTrue(list.ensureUniqueIds())
        assertEquals(3, list.map { it.id }.distinct().size)
        assertEquals("same", list.first().id)
    }

    @Test fun existingWarpIdsStayStable() {
        assertEquals(11, EConfigType.WARP.value)
        assertEquals(12, EConfigType.AMNEZIAWG.value)
        assertEquals(13, EConfigType.OPENVPN.value)
        assertNotEquals(EConfigType.WARP.value, EConfigType.MASQUE.value)
    }
}
