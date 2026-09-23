import comtypes.client as cc
import comtypes.gen.VisaComLib as VisaComLib

rm = cc.CreateObject("VISA.GlobalRM", interface=VisaComLib.IResourceManager)
lcr = cc.CreateObject("VISA.BasicFormattedIO", interface=VisaComLib.IFormattedIO488)
lcr.IO = rm.Open("USB0::0x2A8D::0x2F01::MY54412574::0::INSTR")
lcr.IO.Timeout = 2000 # 2 seconds

def ask(cmd):
    lcr.WriteString(cmd + "\n", True)
    return lcr.ReadString().strip()

# Running:
lcr.WriteString("*CLS\n", True)
lcr.WriteString(":TRIG:SOUR BUS\n", True)
lcr.WriteString(":INIT:CONT ON\n", True)

print("Trigger source:", ask(":TRIG:SOUR?"))
print("Init continuous:", ask(":INIT:CONT?"))
print("Errors:", ask(":SYST:ERR?"))

for i in range(10):
    try:
        print("*TRG result:", ask("*TRG"))
        print(f"TRIG WORKS at try {i+1}")
    except Exception as e:
        lcr.IO.Clear()
        print(f"*TRG FAILED at try {i+1}", e)

lcr.IO.Close()