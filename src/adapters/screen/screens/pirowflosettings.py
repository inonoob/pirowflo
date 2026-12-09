from PIL import ImageFont
from luma.core.render import canvas
from globalParameters import globalParameters

pirowflosettingid = 1
mincounter = 0
# Rows of this screen (128 x 64 pixels): the three inputs (only one can be on), a line, then
# the two broadcasts. The rows are 10 pixels apart; the "Broadcasts" heading became a line to
# make room for the FTMS rower.
ROWS = [  # (y, label)
    (9, "Use SmartRow"),
    (19, "Use S4 Monitor"),
    (29, "Use FTMS rower"),
    (43, "Use Bluetooth LE"),
    (53, "Use Ant+"),
]
LINE_Y = 40
maxcounter = len(ROWS) - 1


def row_states():
    return [globalParameters.SmartRowOn, globalParameters.S4MonitorOn, globalParameters.FTMSOn,
            globalParameters.BluetoothOn, globalParameters.AntplusOn]


# PiRowFlo settings (screenid: 1)
def draw(device):
    font = ImageFont.truetype(globalParameters.font_text, size=10)
    fontawesome = ImageFont.truetype(globalParameters.font_icons, size=10)
    counter = globalParameters.counter
    if counter != globalParameters.oldcounter and counter <= maxcounter and counter >= mincounter:
        globalParameters.oldcounter = counter
        with canvas(device) as draw:
            y = ROWS[counter][0]
            draw.rectangle((0, y, 14, y + 10), outline=255, fill=0)  # cursor, below the icon
            draw.text((5, 1), text="------Interfaces------", font=font, fill="white")
            draw.line((0, LINE_Y, 127, LINE_Y), fill="white")
            for (y, label), on in zip(ROWS, row_states()):
                draw.text((2, y), text="\uf205" if on == 1 else "\uf204", font=fontawesome, fill="white")
                draw.text((20, y + 2), text=label, font=font, fill="white")

    # Keep the cursor in the screen
    if counter > maxcounter: globalParameters.counter = mincounter
    if counter < mincounter: globalParameters.counter = maxcounter

'''
if the joystick button is pushed at the position with the counter number then the following function are exectuded depeding on the 
case
'''
def trigger():
    counter = globalParameters.counter
    print(counter)
    if counter == 0:
        globalParameters.selectInterface("sr")
    elif counter == 1:
        globalParameters.selectInterface("s4")
    elif counter == 2:
        globalParameters.selectInterface("ftms")
    elif counter == 3:
        if globalParameters.BluetoothOn == 0:
            globalParameters.BluetoothOn = 1
        elif globalParameters.BluetoothOn == 1:
            globalParameters.BluetoothOn = 0
            globalParameters.AntplusOn = 1
    elif counter == 4:
        if globalParameters.AntplusOn == 0:
            globalParameters.AntplusOn = 1
        elif globalParameters.AntplusOn == 1:
            globalParameters.AntplusOn = 0
            globalParameters.BluetoothOn = 1
    else:
        return
    globalParameters.safePiRowFlosettings()
    globalParameters.setScreen(pirowflosettingid, counter)
