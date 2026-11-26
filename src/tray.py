from pystray import Icon, MenuItem, Menu
from PIL import Image, ImageDraw
def create_image(width, height, color1, color2):
    # Generate an image and draw a pattern
    image = Image.new('RGB', (width, height), color1)
    dc = ImageDraw.Draw(image)
    dc.rectangle(
        (width // 2, 0, width, height // 2),
        fill=color2)
    dc.rectangle(
        (0, height // 2, width // 2, height),
        fill=color2)

    return image

class Tray(Icon):
    def __init__(self):
        Icon.__init__(self, "test")


class MainMenu(Menu):
    def __init__(self):
        super().__init__()



def click():
    print("hi")

if __name__ == '__main__':
    Icon(
        'test name',
        icon=create_image(32, 32, 'black', 'white'), menu=Menu(MenuItem(text="hi", action=click),
                                                               )).run()