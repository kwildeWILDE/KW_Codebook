#import necessary libraries
from webbrowser import get

import pandas as pd
import numpy as np
import xarray as xr 
import matplotlib.pyplot as plt
import scipy.stats as stats
import os
import glob
import re

########################################### 
# get the datset to create a wind adn temperature profile for July 23-29, 2026

##THE DDOPPLER DATASET## 
july_ddop_dp = r"C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair/fc.ddoppler.z01.c1/JULY_23_29_2026"
july_ddop_df = f"{july_ddop_dp}/order_2832b9a507dc41b490c8e1d55"

#collect every NetCDF file in the directory, in order
nc_files_ddop = sorted(glob.glob(f"{july_ddop_df}/*.nc"))
if not nc_files_ddop:
    raise FileNotFoundError(f"No NetCDF files found in directory: {july_ddop_df}")

def add_start_time(ds):
    # Each file represents one interval; its start time is a global attribute.
    return ds.expand_dims(time=[pd.to_datetime(ds.attrs['start_time'])])

# Add time to each file before concatenating, then remove NaT and duplicate times.
ds_ddop = xr.open_mfdataset(nc_files_ddop, combine='nested', concat_dim='time',
                            preprocess=add_start_time, data_vars='minimal',
                            coords='minimal', compat='override')
ds_ddop = ds_ddop.isel(time=ds_ddop['time'].notnull().values).sortby('time')
ds_ddop = ds_ddop.isel(time=~ds_ddop.get_index('time').duplicated())

print("Successfully loaded FC DDOPPLER Z01 C1 data.")
print(ds_ddop.head())
print('##' * 40)
ddop_time = ds_ddop['time']
print(ddop_time)
ds_ddop['datetime'] = ('time', pd.to_datetime(ds_ddop['time'].astype(str).values))
print(ds_ddop['datetime'])
print('##' * 40)