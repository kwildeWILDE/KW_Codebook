# import nessaseary libraries
from webbrowser import get

import numpy as np
import xarray as xr
from pathlib import Path
import matplotlib.pyplot as plt
import pandas as pd
import matplotlib.dates as mdates
##################################################

#Import the May and July assist.tropoe data

# May 7, 2026 data 

may_dp = r"C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair/s40.assist.tropoe.z01.c0/MAY 07 2026"
may_df = f'{may_dp}/order_c4a43b1d213e49eca9138a756' 

# Collect every NetCDF file in the directory, in order.
nc_files = sorted(Path(may_df).glob("*.nc"))
if not nc_files:
	raise FileNotFoundError(f"No NetCDF files found in {may_df}")

# Each file already has a 'time' coordinate, so combine them directly along it.
ds = xr.open_mfdataset(nc_files, combine="by_coords", data_vars="minimal", coords="minimal", compat="override").sortby("time")


# See the variables and dimensions in the combined dataset.
print("Files loaded:", len(nc_files))
print("Variables:", list(ds.data_vars))
print("Dimensions:", dict(ds.sizes))
print("##" * 20)

print("Height Range:", ds["height"].values.min(), "to", ds["height"].values.max(), "kilometers")
#print in terms of meters
print("Height Range (in meters):", ds["height"].values.min() * 1000, "to", ds["height"].values.max() * 1000, "meters")
print("##" * 20)

# Optionally, you can also print the time range
print("Time Range:", ds["time"].values.min(), "to", ds["time"].values.max(), "UTC")
# convert the time range in terms of MST
print("Time Range (MST):", ds["time"].values.min() - np.timedelta64(7, 'h'), "to", ds["time"].values.max() - np.timedelta64(7, 'h'))

####################
#get a varible of the heigt in terms of meters
height_m = ds["height"].values * 1000
#get the time range fro March 25 00:00 to March 25 23:59 in MST
time_start = np.datetime64("2026-05-07T00:00:00")
time_end = np.datetime64("2026-05-07T23:59:59")   

#create a variable for the selected time range in UTC
ds_selected_utc = ds.sel(time=slice(time_start, time_end))
print("Selected Time Range (MST):", ds_selected_utc["time"].values.min())

## Make print a variable of the height range in meters
height_range_m = (height_m.min(), height_m.max())
print("Height Range (in meters):", height_range_m[0], "to", height_range_m[1], "meters")

# make a list of the the heights in meters and the frequency of valid temperature data across the selected time range
valid_temp_mask = ~np.isnan(ds_selected_utc["temperature"].values)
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
rmsa_ok = (ds_selected_utc["rmsa"] <= 5)
gamma_ok = (ds_selected_utc["gamma"] <= 5)
# above cloud base is suspect when LWP > 5 g/m^2 (cbh is in km, same as height)
above_cloud = (ds_selected_utc["height"] > ds_selected_utc["cbh"]) & (ds_selected_utc["lwp"] > 5)
quality_mask = rmsa_ok & gamma_ok & ~above_cloud   # True = good data

# set bad points to NaN so the plot skips over them
temp_good = ds_selected_utc["temperature"].where(quality_mask)
time_mst = ds_selected_utc["time"].values - np.timedelta64(7, 'h')

# plot the may 7th temperature over time and height
time_utc = ds_selected_utc["time"].values
import matplotlib.pyplot as plt

height_500m = height_m[height_m <= 500]
temp_500m = temp_good.isel(height=np.where(height_m <= 500)[0])

height_2km = height_m[height_m <= 2000]
temp_2km = temp_good.isel(height=np.where(height_m <= 2000)[0])

mixing_ratio = ds_selected_utc["waterVapor"]
mixing_ratio_500m = mixing_ratio.isel(height=np.where(height_m <= 500)[0])
mixing_ratio_2km = mixing_ratio.isel(height=np.where(height_m <= 2000)[0])

fig, (ax1,ax2,ax3,ax4) = plt.subplots(4, 1, figsize=(12, 10), sharex=True)

mesh1 = ax1.contourf(time_utc, height_500m, temp_500m.values.T, levels=20, cmap="coolwarm")
fig.colorbar(mesh1, ax=ax1, label="Temperature (°C)")
ax1.set_ylabel("Height (m)")
ax1.set_title("Temperature from assist.tropoe on May 7, 2026 (up to 500 m)")
mesh2 = ax2.contourf(time_utc, height_2km, temp_2km.values.T, levels=20, cmap="coolwarm")
fig.colorbar(mesh2, ax=ax2, label="Temperature (°C)")
ax2.set_ylabel("Height (m)")
ax2.set_title("Temperature from assist.tropoe on May 7, 2026 (up to 2 km)")
mesh3 = ax3.contourf(time_utc, height_500m, mixing_ratio_500m.values.T, levels=20, cmap="viridis")
fig.colorbar(mesh3, ax=ax3, label="Mixing Ratio (g/kg)")
ax3.set_ylabel("Height (m)")
ax3.set_title("Mixing Ratio from assist.tropoe on May 7, 2026 (up to 500 m)")
mesh4 = ax4.contourf(time_utc, height_2km, mixing_ratio_2km.values.T, levels=20, cmap="viridis")
fig.colorbar(mesh4, ax=ax4, label="Mixing Ratio (g/kg)")
ax4.set_xlabel("Time (UTC)")
ax4.set_ylabel("Height (m)")
ax4.set_title("Mixing Ratio from assist.tropoe on May 7, 2026 (up to 2 km)")


plt.tight_layout()
plt.show()
###############################################################################

#Pull the July 23-29 assist data
july_dp = r"C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair/s40.assist.tropoe.z01.c0/JULY23-29 2026"
july_df = f'{july_dp}/order_b0b0bfbb61fc42af973ab0d7e'

# Collect every NetCDF file in the directory, in order.
nc_files = sorted(Path(july_df).glob("*.nc"))
if not nc_files:
	raise FileNotFoundError(f"No NetCDF files found in {july_df}")

# Each file already has a 'time' coordinate, so combine them directly along it.
ds = xr.open_mfdataset(nc_files, combine="by_coords", data_vars="minimal", coords="minimal", compat="override").sortby("time")


# See the variables and dimensions in the combined dataset.
print("Files loaded:", len(nc_files))
print("Variables:", list(ds.data_vars))
print("Dimensions:", dict(ds.sizes))
print("##" * 20)

print("Height Range:", ds["height"].values.min(), "to", ds["height"].values.max(), "kilometers")
#print in terms of meters
print("Height Range (in meters):", ds["height"].values.min() * 1000, "to", ds["height"].values.max() * 1000, "meters")
print("##" * 20)

# Optionally, you can also print the time range
print("Time Range:", ds["time"].values.min(), "to", ds["time"].values.max(), "UTC")
# convert the time range in terms of MST
print("Time Range (MST):", ds["time"].values.min() - np.timedelta64(7, 'h'), "to", ds["time"].values.max() - np.timedelta64(7, 'h'))

####################
#get a varible of the heigt in terms of meters
height_m = ds["height"].values * 1000

# get the time range rom july 23-29, 2026 UTC 
time_start = np.datetime64("2026-07-23T00:00:00")
time_end = np.datetime64("2026-07-30T00:00:00")
ds = ds.sel(time=slice(time_start, time_end))

#create a variable for the selected time range in UTC
ds_selected_utc = ds.sel(time=slice(time_start, time_end))
print("Selected Time Range (UTC):", ds_selected_utc["time"].values.min())

## Make print a variable of the height range in meters
height_range_m = (height_m.min(), height_m.max())
print("Height Range (in meters):", height_range_m[0], "to", height_range_m[1], "meters")

# make a list of the the heights in meters and the frequency of valid temperature data across the selected time range
valid_temp_mask = ~np.isnan(ds_selected_utc["temperature"].values)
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
rmsa_ok = (ds_selected_utc["rmsa"] <= 5)
gamma_ok = (ds_selected_utc["gamma"] <= 5)
# above cloud base is suspect when LWP > 5 g/m^2 (cbh is in km, same as height)
above_cloud = (ds_selected_utc["height"] > ds_selected_utc["cbh"]) & (ds_selected_utc["lwp"] > 5)
quality_mask = rmsa_ok & gamma_ok & ~above_cloud   # True = good data

# set bad points to NaN so the plot skips over them
temp_good = ds_selected_utc["temperature"].where(quality_mask)
time_mst = ds_selected_utc["time"].values - np.timedelta64(7, 'h')

# plot the temperature and the water vapor for the selected times 
time_utc = ds_selected_utc["time"].values
import matplotlib.pyplot as plt

height_500m = height_m[height_m <= 500]
temp_500m = temp_good.isel(height=np.where(height_m <= 500)[0])

height_2km = height_m[height_m <= 2000]
temp_2km = temp_good.isel(height=np.where(height_m <= 2000)[0])

mixing_ratio = ds_selected_utc["waterVapor"]
mixing_ratio_500m = mixing_ratio.isel(height=np.where(height_m <= 500)[0])
mixing_ratio_2km = mixing_ratio.isel(height=np.where(height_m <= 2000)[0])

fig, (ax1,ax2,ax3,ax4) = plt.subplots(4, 1, figsize=(12, 10), sharex=True)

mesh1 = ax1.contourf(time_utc, height_500m, temp_500m.values.T, levels=20, cmap="coolwarm")
fig.colorbar(mesh1, ax=ax1, label="Temperature (°C)")
ax1.set_ylabel("Height (m)")
ax1.set_title("Temperature from assist.tropoe on July 23-29, 2026 (up to 500 m)")
mesh2 = ax2.contourf(time_utc, height_2km, temp_2km.values.T, levels=20, cmap="coolwarm")
fig.colorbar(mesh2, ax=ax2, label="Temperature (°C)")
ax2.set_ylabel("Height (m)")
ax2.set_title("Temperature from assist.tropoe on July 23-29, 2026 (up to 2 km)")
mesh3 = ax3.contourf(time_utc, height_500m, mixing_ratio_500m.values.T, levels=20, cmap="viridis")
fig.colorbar(mesh3, ax=ax3, label="Mixing Ratio (g/kg)")
ax3.set_ylabel("Height (m)")
ax3.set_title("Mixing Ratio from assist.tropoe on July 23-29, 2026 (up to 500 m)")
mesh4 = ax4.contourf(time_utc, height_2km, mixing_ratio_2km.values.T, levels=20, cmap="viridis")
fig.colorbar(mesh4, ax=ax4, label="Mixing Ratio (g/kg)")
ax4.set_xlabel("Time (UTC)")
ax4.set_ylabel("Height (m)")
ax4.set_title("Mixing Ratio from assist.tropoe on July 23-29, 2026 (up to 2 km)")


plt.tight_layout()
plt.show()