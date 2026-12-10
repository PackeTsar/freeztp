# pylint: disable=invalid-name, consider-using-f-string, missing-docstring, redefined-outer-name
import asyncio
import pysnmp.hlapi.v3arch.asyncio as psa

async def query_snmp(host, community, oid):
    iterator = psa.get_cmd(
        psa.SnmpEngine(),
        psa.CommunityData(community, mpModel=1),
        await psa.UdpTransportTarget.create((host, 161)),
        psa.ContextData(),
        psa.ObjectType(psa.ObjectIdentity(oid)),
    )

    _, _, _, varBinds = await iterator

    psa.SnmpEngine().close_dispatcher()
    return varBinds[0][1] if varBinds else None

host = "192.168.1.6"
cmnty = "secretcommunity"
oid = "1.3.6.1.2.1.47.1.1.1.1.11.1001"

data = str(asyncio.run(query_snmp(host, cmnty, oid)))
print(data)
