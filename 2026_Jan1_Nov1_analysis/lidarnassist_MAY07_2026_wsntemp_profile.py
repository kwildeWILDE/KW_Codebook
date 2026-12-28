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

####################
#get a varible of the heigt in terms of meters
height_m = ds_ass["height"].values * 1000
#get the time range fro March 25 00:00 to March 25 23:59 in MST
time_start = np.datetime64("2026-05-07T00:00:00")
time_end = np.datetime64("2026-05-07T23:59:59")   

#create a variable for the selected time range in UTC
ds_ass_selected_utc = ds_ass.sel(time=slice(time_start, time_end))
print("Selected Time Range (MST):", ds_ass_selected_utc["time"].values.min())

## Make print a variable of the height range in meters
height_range_m = (height_m.min(), height_m.max())
print("Height Range (in meters):", height_range_m[0], "to", height_range_m[1], "meters")

# make a list of the the heights in meters and the frequency of valid temperature data across the selected time range
valid_temp_mask = ~np.isnan(ds_ass_selected_utc["temperature"].values)
valid_height_indices = np.any(valid_temp_mask, axis=0).nonzero()[0]
valid_heights = height_m[valid_height_indices]
height_frequency = np.sum(valid_temp_mask, axis=0)[valid_height_indices]
for h, f in zip(valid_heights, height_frequency):
    print(f"Height: {h} meters, Frequency of Valid Temperature Data: {f}")

#From the notes from WDH: 
## "Data with rmsa > 5 and gamma > 1 should be rejected.
##  Data above cloud base height if the liquid water path is greater than 5 g/m^2 are also suspect."

#create a quality mask (time, height) based on the notes from WDH
# rmsa and gamma are per-time values, so broadcast them across height
rmsa_ok = (ds_ass_selected_utc["rmsa"] <= 5)
gamma_ok = (ds_ass_selected_utc["gamma"] <= 5)
# above cloud base is suspect when LWP > 5 g/m^2 (cbh is in km, same as height)
above_cloud = (ds_ass_selected_utc["height"] > ds_ass_selected_utc["cbh"]) & (ds_ass_selected_utc["lwp"] > 5)
quality_mask = rmsa_ok & gamma_ok & ~above_cloud   # True = good data

# set bad points to NaN so the plot skips over them
temp_good = ds_ass_selected_utc["temperature"].where(quality_mask)
time_mst = ds_ass_selected_utc["time"].values - np.timedelta64(7, 'h')


time_utc = ds_ass_selected_utc["time"].values

#create a filtered data set variable for all variables in the selected time range
ds_ass_filtered = ds_ass_selected_utc.where(quality_mask)
ds_ass_filtered['datetime'] = ('time', pd.to_datetime(ds_ass_filtered['time'].astype(str).values))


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

# Align datasets by datetime index for further analysis
#######################################################################
# since the dataset loaded in well now it's time to algin them time wise 
ds_z02['datetime'] = ('time', pd.to_datetime(ds_z02['time'].astype(str).values))
ds_ass_filtered['datetime'] = ('time', pd.to_datetime(ds_ass_filtered['time'].astype(str).values))
ds_ddop['datetime'] = ('time', pd.to_datetime(ds_ddop['time'].astype(str).values))
ds_z01 = ds_z01.set_index(time='datetime')
ds_z02 = ds_z02.set_index(time='datetime')
ds_ass_filtered = ds_ass_filtered.set_index(time='datetime')
ds_ddop = ds_ddop.set_index(time='datetime')

print("Datasets successfully aligned by datetime index.")
print('##' * 40)
print("Z01 dataset head:")
print(ds_z01.head())
print('##' * 40)
print("Z02 dataset head:")
print(ds_z02.head())
print('##' * 40)
print("ASSIST filtered dataset head:")
print(ds_ass_filtered.head())
print('##' * 40)
print("May 07 Doppler dataset head:")
print(ds_ddop.head())
print('##' * 40)

#######################################################
####################################################################
# With all of the datasets aligned in UTC now it's time to make a wind profile plots
## With the Z01, Z02, and the ddoppler (April and May) datasets, we can create wind profile plots
# make the hegith of the wind speed profile plot up to 500 m
MAX_ALT = 500          # m

# The dual-Doppler data is an x/y grid (m east/north of its origin), so
# take the vertical column closest to the S40 site (coordinates from ASSIST).
s40_lat, s40_lon = float(ds_ass['lat']), float(ds_ass['lon'])
origin_lat = float(ds_ddop.attrs['origin_lat'])
origin_lon = float(ds_ddop.attrs['origin_lon'])
s40_x = (s40_lon - origin_lon) * 111320 * np.cos(np.radians(origin_lat))
s40_y = (s40_lat - origin_lat) * 111320
ddop_s40 = ds_ddop['WS'].sel(x=s40_x, y=s40_y, method='nearest')

# ASSIST is not included: it measures temperature and humidity, not wind.
# (label, wind speed, height dimension), all heights in meters
wind_profiles = [
    ('Lidar Z01', ds_z01['WS'], 'height'),
    ('Lidar Z02', ds_z02['wind_speed'].where(ds_z02['qc_wind_speed'] == 0), 'distance'),
    ('Dual-Doppler at S40', ddop_s40, 'z'),
]

# Don't substitute a profile from much earlier or later if there is a data gap
MAX_TIME_OFFSET = pd.Timedelta('30min')

event_days = {
    'May 7': [
        '2026-05-07 08:00',
        '2026-05-07 09:00',
        '2026-05-07 13:00',
        '2026-05-07 15:00'
    ]
}

for day, times in event_days.items():
    fig, axes = plt.subplots(2, 2, figsize=(11, 9), sharex=True, sharey=True)
    for ax, time in zip(axes.flat, times):
        target = pd.Timestamp(time)
        for label, wind_speed, height_dim in wind_profiles:
            profile = wind_speed.sel(time=target, method='nearest')
            actual = pd.Timestamp(profile['time'].values)
            profile = profile.where(profile[height_dim] <= MAX_ALT, drop=True)
            if abs(actual - target) > MAX_TIME_OFFSET or not profile.notnull().any():
                print(f"No {label} data near {time} UTC")
                continue
            ax.plot(profile.values, profile[height_dim].values, marker='.',
                    label=f'{label} ({actual:%H:%M})')
        ax.set_title(f'{time} UTC')
        ax.set_ylim(0, MAX_ALT)
        ax.grid(True)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=8)
    fig.supxlabel('Wind speed (m/s)')
    fig.supylabel('Height (m)')
    fig.suptitle(f'Wind speed profiles - {day}, 2026')
    plt.tight_layout()
    plt.show()

#############################################

# Do the same for the combined wind speed and temperature (from the assist dataset) 
#profiled for the selected May 07 times.

