"""Bounded exact decimal engineering unit conversion; never uses a model."""
from decimal import Decimal, localcontext
import re
from localfirst_policy import PolicyError

_PREFIXES={"p":-12,"n":-9,"u":-6,"µ":-6,"μ":-6,"m":-3,"":0,"k":3,"M":6,"G":9}
_BASES={"V":"voltage","A":"current","W":"active power","VA":"apparent power",
        "var":"reactive power","Ω":"resistance","F":"capacitance","H":"inductance",
        "Hz":"frequency","s":"time","J":"energy","Wh":"energy-hour"}
_UNITS={prefix+symbol:(dimension,exponent,prefix+symbol)
        for symbol,dimension in _BASES.items() for prefix,exponent in _PREFIXES.items()}
# This version supports prefixes of each base unit only. Wh/J cross-family
# conversion is intentionally not supported. W, VA and var remain distinct.
_ALIASES={}
for name,symbol in (("volt","V"),("ampere","A"),("amp","A"),("watt","W"),
                    ("ohm","Ω"),("farad","F"),("henry","H"),("hertz","Hz"),
                    ("second","s"),("joule","J"),("watthour","Wh")):
    for word,prefix in (("",""),("pico","p"),("nano","n"),("micro","µ"),("milli","m"),
                        ("kilo","k"),("mega","M"),("giga","G")):
        _ALIASES[word+name]=prefix+symbol
        _ALIASES[word+(name[:-1]+"ies" if name=="henry" else name if name=="hertz" else name+"s")]=prefix+symbol
# Common ASCII resistance spellings preserve the prefix case.
for prefix in _PREFIXES:
    _UNITS[prefix+"ohm"]=_UNITS[prefix+"Ω"]
    _UNITS[prefix+"Ohm"]=_UNITS[prefix+"Ω"]
_NUMBER=r"[+-]?(?:[0-9]{1,24}(?:\.[0-9]{1,24})?|\.[0-9]{1,24})(?:[eE][+-]?[0-9]{1,2})?"
_UNIT=r"[A-Za-zµμΩ]{1,24}"
_BODY=rf"({_NUMBER}) *({_UNIT}) +(?i:to|in|into) +({_UNIT})"
_EXPLICIT=re.compile(rf"{_BODY}")
_NATURAL=re.compile(rf"(?:(?i:please +convert|convert|what is|what's) +)?({_BODY})")
_LIMIT=Decimal("1e24")
_FLOOR=Decimal("1e-24")

def _unit(text):
    return _UNITS.get(text) or _UNITS.get(_ALIASES.get(text.lower(),""))

def natural_conversion(prompt):
    """Recognize a whole simple conversion; not questions with added tasks."""
    if type(prompt) is not str or not 1<=len(prompt)<=160:return None
    # Strip only ordinary spaces and at most one terminal punctuation mark.
    text=prompt.strip(" ")
    if text.endswith("?"):text=text[:-1].rstrip(" ")
    m=_NATURAL.fullmatch(text)
    if not m:return None
    # Don't hijack unrelated general prompts or two unknown units.
    if not (_unit(m[3]) or _unit(m[4])):return None
    return m[1]

def _fmt(value):
    if value==0:return "0"
    s=format(value,"f")
    return s.rstrip("0").rstrip(".") if "." in s else s

def convert_units(arg):
    if type(arg) is not str or not 1<=len(arg)<=160:
        raise PolicyError("Use /convert 2.5 kW to W")
    m=_EXPLICIT.fullmatch(arg.strip(" "))
    if not m:raise PolicyError("Use /convert 2.5 kW to W (one number, two case-sensitive unit symbols)")
    number,source,target=m.groups()
    a,b=_unit(source),_unit(target)
    if a is None or b is None:
        raise PolicyError("Unsupported unit; symbol case matters (mW and MW differ).")
    if a[0]!=b[0]:
        raise PolicyError("Different unit families; no conversion performed. W, VA and var need circuit information; Wh/J cross-family conversion is not supported here.")
    v=Decimal(number)
    if v.copy_abs()>_LIMIT or (v and v.copy_abs()<_FLOOR):
        raise PolicyError("Value outside supported range (nonzero magnitudes 1e-24 to 1e24).")
    with localcontext() as ctx:
        ctx.prec=80
        # All supported direct scale changes are integer powers of ten.
        result=v.scaleb(a[1]-b[1])
        if result.copy_abs()>_LIMIT or (result and result.copy_abs()<_FLOOR):
            raise PolicyError("Converted value outside supported range.")
        return f"{_fmt(v)} {a[2]} = {_fmt(result)} {b[2]}"
