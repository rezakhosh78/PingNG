from .base import Method

class Plain(Method):
    group = "baseline"
    whole = True

class Renamed(Plain):
    group = "name"

    def real_name(self, name, a):
        return self.spell(name)

def mixed_case(name):
    return ''.join(c.upper() if k % 2 else c for k, c in enumerate(name.lower()))

def trailing_dot(name):
    return name + '.'

METHODS = [
    Plain("plain", "sends the ClientHello unchanged"),
    Plain("plain-white", "sends an unchanged ClientHello for WHITELISTED_DOMAIN, to check that it passes", where="test", white=True),
    Renamed("name-case", "writes the SNI in mixed case (nAmE.cOm)", where="test", spell=mixed_case),
    Renamed("name-dot", "adds a trailing dot to the SNI (name.com.)", where="test", spell=trailing_dot),
]
