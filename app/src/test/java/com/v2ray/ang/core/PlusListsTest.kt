package com.v2ray.ang.core
import org.junit.Test
class PlusListsTest {
    @Test fun inputExamples(){
    fun verify(raw:String,expected:String,ip:Boolean=false){
    val got=PlusLists.parse(raw,ip).joinToString(",")
    check(got==expected){"$raw => $got"}
    check(PlusLists.parse(got,ip).joinToString(",")==got)
    }
    verify("1.1.1.18.8.8.8","1.1.1.1,8.8.8.8",true)
    verify("192.168.1.1192.168.1.2","192.168.1.1,192.168.1.2",true)
    verify("۸.۸.۸.۸،1.1.1.1; 8.8.8.8,","8.8.8.8,1.1.1.1",true)
    verify("a.comb.netc.org","a.com,b.net,c.org")
    verify("www.google.comwww.example.ir","www.google.com,www.example.ir")
    verify("Example.com,example.org\n test.ir|one.io","example.com,example.org,test.ir,one.io")
    verify("https://www.company.com/path","www.company.com")
    verify("a.com،b.ir, a.com","a.com,b.ir")
    verify("chatgpt.com،Example.org\nexample.net,chatgpt.com","chatgpt.com,example.org,example.net")
    verify("chatgpt.com, dash.cloudflare.com","chatgpt.com,dash.cloudflare.com")
    verify("dash.cloudflare.com","dash.cloudflare.com")
    verify("","")
    check(!PlusLists.validIp("256.1.1.1"))
    }
}
