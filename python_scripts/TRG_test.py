import comtypes.client as cc
import comtypes.gen.VisaComLib as VisaComLib

rm = cc.CreateObject("VISA.GlobalRM", interface=VisaComLib.IResourceManager)
lcr = cc.CreateObject("VISA.BasicFormattedIO", interface=VisaComLib.IFormattedIO488)
lcr.IO = rm.Open("USB0::0x2A8D::0x2F01::MY54412574::0::INSTR")
lcr.IO.Timeout = 5000

def ask(cmd):
    lcr.WriteString(cmd + "\n", True)
    return lcr.ReadString().strip()

lcr.WriteString("*CLS\n", True)
lcr.WriteString(":TRIG:SOUR BUS\n", True)
lcr.WriteString(":INIT:CONT ON\n", True)

print("Trigger source:", ask(":TRIG:SOUR?"))
print("Init continuous:", ask(":INIT:CONT?"))
print("Errors:", ask(":SYST:ERR?"))

try:
    print("*TRG result:", ask("*TRG"))
    print("TRIG WORKS")
except Exception as e:
    print("*TRG FAILED:", e)

lcr.IO.Close()