#import liabaries 
from webbrowser import get

import glob
import os
from PIL import Image
##############################################

#Pull the image files
dp = 'C:/Users/kwilde/OneDrive - NLR/Pictures/WDH_plots/fc.ddoppler.z01.c1/may_07_2026'
image_folder = f'{dp}/order_0986fc1d86b9465193bda9d9e'

#collect the images from the image folder 
image_files = sorted(glob.glob(os.path.join(image_folder, '*')))

#Open the images and create an animated GIF
images = [Image.open(image_file) for image_file in image_files]
images[0].save(
    os.path.join(image_folder, 'ddoppler_WDH_may072026.gif'),
    save_all=True,
    append_images=images[1:],
    duration=500,
    loop=0
)