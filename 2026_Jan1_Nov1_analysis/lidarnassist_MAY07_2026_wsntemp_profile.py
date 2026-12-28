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
#Get the datasets to create a wind and temperature profile for may 7, 2026 at certain times

#Upload the lidar.z01 dataset for May 07, 2026 
may_z01_dp = r"C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair/fc.ddoppler.z01.c1/MAY_07_2026"
may_z01_df = f"{may_z01_dp}/order_e8f1ac273e4a4d21b56a2d563"

#collect every NetCDF file in the directory, in order
nc_files_z01 = sorted(glob.glob(f"{may_z01_df}/*.nc"))
if not nc_files_z01:
    raise FileNotFoundError(f"No NetCDF files found in directory: {may_z01_df}")

def add_start_time(ds):
    # Each file represents one interval; its start time is a global attribute.
    return ds.expand_dims(time=[pd.to_datetime(ds.attrs['start_time'])])

# Add time to each file before concatenating, then remove NaT and duplicate times.
ds_z01 = xr.open_mfdataset(nc_files_z01, combine='nested', concat_dim='time',
                           preprocess=add_start_time, data_vars='minimal',
                           coords='minimal', compat='override')
ds_z01 = ds_z01.isel(time=ds_z01['time'].notnull().values).sortby('time')
ds_z01 = ds_z01.isel(time=~ds_z01.get_index('time').duplicated())

print("Successfully loaded S40 LIDAR Z01 C1 data.")
print(ds_z01.head())
print('##' * 40)
z01_time = ds_z01['time']
print(z01_time)
ds_z01['datetime'] = ('time', pd.to_datetime(ds_z01['time'].astype(str).values))
print(ds_z01['datetime'])
print('##' * 40)