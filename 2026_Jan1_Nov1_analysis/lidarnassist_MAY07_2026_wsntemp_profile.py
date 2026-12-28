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

#Upload the fc.ddoppler.z01 dataset for May 07, 2026
may_ddop_df = r"C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair/fc.ddoppler.z01.c1/MAY_07_2026"
may_ddop_df = f"{may_ddop_df}/order_e8f1ac273e4a4d21b56a2d563"

#collect every NetCDF file in the directory, in order
nc_files_ddop = sorted(glob.glob(f"{may_ddop_df}/*.nc"))
if not nc_files_ddop:
    raise FileNotFoundError(f"No NetCDF files found in directory: {may_ddop_df}")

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

#######################################################################################
# Uplading the z02 dataset for May 07, 2026 
may_z02_dp = r"C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair/s40.lidar.z02.c0/MAY_07_2026"
may_z02_df = f"{may_z02_dp}/order_68b951a7bd834c7f970b03312"

#collect every NetCDF file in the directory, in order
nc_files_z02 = sorted(glob.glob(f"{may_z02_df}/*.nc"))
if not nc_files_z02:
    raise FileNotFoundError(f"No NetCDF files found in directory: {may_z02_df}")

#each file has a time cordinate, so combine them directly along it.
ds_z02 = xr.open_mfdataset(nc_files_z02, combine='nested', concat_dim='time',
                           data_vars='minimal', coords='minimal', compat='override')
ds_z02 = ds_z02.isel(time=ds_z02['time'].notnull().values).sortby('time')
ds_z02 = ds_z02.isel(time=~ds_z02.get_index('time').duplicated())

print("Successfully loaded S40 LIDAR Z02 C0 data.")
print(ds_z02.head(10))
print('##' * 40)

###########################################################
# Upload the assist.tropoe dataset for May 07, 2026

# May 7, 2026 data 

may_ass_dp = r"C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair/s40.assist.tropoe.z01.c0/MAY 07 2026"
may_ass_df = f'{may_ass_dp}/order_c4a43b1d213e49eca9138a756' 

# Collect every NetCDF file in the directory, in order.
nc_files_ass = sorted(glob.glob(f"{may_ass_df}/*.nc"))
if not nc_files_ass:
	raise FileNotFoundError(f"No NetCDF files found in {may_ass_df}")

# Each file already has a 'time' coordinate, so combine them directly along it.
ds_ass = xr.open_mfdataset(nc_files_ass, combine="by_coords", data_vars="minimal", coords="minimal", compat="override").sortby("time")


# See the variables and dimensions in the combined dataset.
print("Files loaded:", len(nc_files_ass))
print("Variables:", list(ds_ass.data_vars))
print("Dimensions:", dict(ds_ass.sizes))
print("##" * 20)

print("Height Range:", ds_ass["height"].values.min(), "to", ds_ass["height"].values.max(), "kilometers")
#print in terms of meters
print("Height Range (in meters):", ds_ass["height"].values.min() * 1000, "to", ds_ass["height"].values.max() * 1000, "meters")
print("##" * 20)

# Optionally, you can also print the time range
print("Time Range:", ds_ass["time"].values.min(), "to", ds_ass["time"].values.max(), "UTC")

###################################################################

# upload the actual z01 dataset for May 07, 2026

may_z01_dp = r"C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair/s40.lidar.z01.c1/MAY_07_2026"
may_z01_df = f"{may_z01_dp}/order_016158e911504ad6939fc29b1"

#collect every NetCDF file in the directory, in order
nc_files_z01 = sorted(glob.glob(f"{may_z01_df}/*.nc"))
if not nc_files_z01:
    raise FileNotFoundError(f"No NetCDF files found in directory: {may_z01_df}")

#some files contain NaT times, which breaks by_coords' monotonic check,
#so concatenate along time, drop NaT/duplicate times, then sort.
ds_z01 = xr.open_mfdataset(nc_files_z01, combine='nested', concat_dim='time',
                           data_vars='minimal', coords='minimal', compat='override')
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
##########################################################