import time
import comtypes.client as cc
import comtypes.gen.VisaComLib as VisaComLib

def connect_lcr():
    rm = cc.CreateObject("VISA.GlobalRM", interface=VisaComLib.IResourceManager)
    lcr = cc.CreateObject("VISA.BasicFormattedIO", interface=VisaComLib.IFormattedIO488)
    visa_address = "USB0::0x2A8D::0x2F01::MY54412574::0::INSTR"
    print(f"Connecting to keysight meter: {visa_address}")
    lcr.IO = rm.Open(visa_address)

    time.sleep(0.5)
    lcr.WriteString("*CLS\n", True)
    time.sleep(0.2)
    lcr.WriteString(":FUNC:IMP CPD\n", True)
    lcr.WriteString(":TRIG:SOUR BUS\n", True)        # computer-triggered ***
    lcr.WriteString(":INIT:CONT ON\n", True)         # keep trigger system armed ***
    time.sleep(0.2)
    
    return lcr

def git_change_demo():
    print("This is a demo function for git change.")
