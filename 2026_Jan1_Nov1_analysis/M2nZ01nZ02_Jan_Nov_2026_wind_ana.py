#import necessary libraries
from webbrowser import get

import numpy as np
import pandas as pd
import matplotlib as mpl
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from scipy import stats
import xarray as xr
import glob
import os
import re
import scipy.stats as stats
from scipy.stats import weibull_min, norm, gaussian_kde
from scipy.stats import linregress

mpl.rcParams.update({
    'font.family': 'serif',
    'font.size': 12,
    'mathtext.fontset': 'cm',
    'savefig.dpi': 300,
})

#################################################################
#Pulling the 1-min Jan-Nov 2026 M2 data

dp_m2 ="C:/Users/kwilde/OneDrive - NLR/Documents"
file_path_m2 = f"{dp_m2}/M2_1min_JanNov_2026_multivar_Datapull.xlsx"

#read the file 
#read the file 
#read_excel is slow, so cache it as a pickle and reuse it until the Excel file changes
cache_m2 = file_path_m2.replace('.xlsx', '_cache.pkl')
if os.path.exists(cache_m2) and os.path.getmtime(cache_m2) > os.path.getmtime(file_path_m2):
    ds_m2 = pd.read_pickle(cache_m2)
else:
    ds_m2 = pd.read_excel(file_path_m2)
    ds_m2.to_pickle(cache_m2)

print("Number of raw data points:", len(ds_m2))

#Convert to UTC 
#The current M2 data is in MST to UTC is +7 hours
#establish the regular datetime index to be readable
mst_time = pd.to_datetime(ds_m2['DATE (MM/DD/YYYY)']).astype(str) + ' ' + ds_m2['MST'].astype(str)

ds_m2['datetime'] = pd.to_datetime(mst_time)
ds_m2['datetime_utc'] = ds_m2['datetime'] + pd.Timedelta(hours=7)


#read to see if the time conversion worked correctly
# print(ds_m2[['datetime', 'datetime_utc']].head())
# Awesome 'datetime_utc" works perfectly #

#Getting thedata quality mesh for the M2 dataset
status_code = ds_m2['EFM Status Code']
#make a mask for good quality code
#that skips the poor quality data (EFM Status Code > 10 )
good_quality_mask = status_code <= 10
ds_m2 = ds_m2.loc[good_quality_mask]

#read to see if the quality filtering worked correctly
# print(ds_m2[['EFM Status Code']].head())
# Quality mesh works !!

# Another filter through the dataset is for it to skip over unrealisitic values like '-99999'
ds_m2 = ds_m2.replace(-99999, np.nan)

# Remove complete runs of three or more hourly readings that are flat in any variable.
flat_threshold = 5 # consecutive minute readings
flat_tolerance = 1e-6
flat_columns = [ 
    'Temperature @ 2m [deg C]',
    'Temperature @ 50m [deg C]',
    'Temperature @ 80m [deg C]',
    'Specific Humidity [g/Kg]',
    'Avg Wind Speed @ 2m [m/s]',
    'Avg Wind Speed @ 5m [m/s]',
    'Avg Wind Speed @ 10m [m/s]',
    'Avg Wind Speed @ 20m [m/s]',
    'Avg Wind Speed @ 50m [m/s]',
    'Avg Wind Speed @ 80m [m/s]',
    'Avg Wind Direction @ 2m [deg]',
    'Avg Wind Direction @ 5m [deg]',
    'Avg Wind Direction @ 10m [deg]',
    'Avg Wind Direction @ 20m [deg]',
    'Avg Wind Direction @ 50m [deg]',
    'Avg Wind Direction @ 80m [deg]',
    'Richardson Number (2-50m)'

]
before_flat_filter = len(ds_m2)
ordered_m2 = ds_m2.sort_values('datetime_utc')
consecutive_hour = ordered_m2['datetime_utc'].diff().eq(pd.Timedelta(minutes=1))
flat_mask = pd.Series(False, index=ordered_m2.index)
for column in flat_columns:
    same_as_previous = ordered_m2[column].diff().abs().le(flat_tolerance) & consecutive_hour
    runs = (~same_as_previous).cumsum()
    run_length = ordered_m2[column].groupby(runs).transform('size')
    flat_mask |= ordered_m2[column].notna() & run_length.ge(flat_threshold)

ds_m2 = ds_m2.loc[~flat_mask]

print("Number of data points before flat filter:", before_flat_filter)
print("Number of data points removed by flat filter:", before_flat_filter - len(ds_m2))
print("Number of data points after flat filter:", len(ds_m2))

# At this point, the dataset has been filtered for quality and flat runs.
# create an dataset variable name that can be used for further analysis
#contains the UTC datatimes all of the data quality and flat run filters applied
ds_m2_filtered = ds_m2.sort_values('datetime_utc').copy()
print("Filtered dataset created." , ds_m2_filtered.head())
print("Number of data points in filtered dataset:", len(ds_m2_filtered))

# Resample M2 data into 10-minute intervals
ds_m2_10min = (
    ds_m2_filtered.set_index('datetime_utc')
    .resample('10min')
    .mean(numeric_only=True)
    .reset_index()
)
print("10-minute resampled dataset created.", ds_m2_10min.head())
print("Number of data points in 10-minute dataset:", len(ds_m2_10min))
#########################################################################################
# Pulling the z02 dataset

# Pulling the wind data from the WDH s40.lidars
#s40.lidar.z02.c0
###PULLING THE DATA FROM THE S40.LIDAR.Z02.C0 (WindCube)FROM WDH ################

dp_z02 = "C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair"
dfp_z02 = f"{dp_z02}//s40.lidar.z02.c0/order_c49108bd613c4728aa7bdb10e"

#collect every NetCDF file in the directory, in order
nc_files_z02 = sorted(glob.glob(f"{dfp_z02}/*.nc"))
if not nc_files_z02:
    raise FileNotFoundError(f"No NetCDF files found in directory: {dfp_z02}")

#each file has a time cordinate, so combine them directly along it.
ds_z02 = xr.open_mfdataset(nc_files_z02, combine='nested', concat_dim='time',
                           data_vars='minimal', coords='minimal', compat='override')
ds_z02 = ds_z02.isel(time=ds_z02['time'].notnull().values).sortby('time')
ds_z02 = ds_z02.isel(time=~ds_z02.get_index('time').duplicated())

print("Successfully loaded S40 LIDAR Z02 C0 data.")
print(ds_z02.head(10))

################################################################################
# Pulling the Z01 (Halo) dataset 

##PULLING THE DATA FROM THE S40.LIDAR.Z01.C1 FROM WDH #######
dp_z01 = "C:/Users/kwilde/OneDrive - NLR/Documents/GitHub/KW_Codebook/WDH_Data/corsair"
dfp_z01 = f"{dp_z01}//s40.lidar.z01.c1/order_4bd91d738cb843c1858914989"

#collect every NetCDF file in the directory, in order
nc_files_z01 = sorted(glob.glob(f"{dfp_z01}/*.nc"))
if not nc_files_z01:
    raise FileNotFoundError(f"No NetCDF files found in directory: {dfp_z01}")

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
######################################################################################
#Now that the datasets are loaded, Let's double check that they all have 10 min intervals
#and that the timestamps are aligned (if available) across the datasets.
# When it comes to the M2 dataset, "re-sample" it as so that it has the same time interval as the Z01 and Z02 datasets (10 minutes)
# Within the Z01 and Z02 datasets, ensure that the time intervals are consistent and any flat runs are masked.
#for example, for the data with the timestamp as of 00:05 is the average of the data from 00:00 to 00:10. 
# This can be achieved using the resample method in xarray, specifying the time interval and the aggregation function (mean).

#double check that the resampling aligns with the desired 10-minute intervals for Z01 and Z02 datasets.
#Check the sampling interval of each lidar dataset ('T' was removed in pandas; use 'min')
t_z01 = ds_z01.get_index('time')
t_z02 = ds_z02.get_index('time')
print("Z01 interval counts:\n", pd.Series(t_z01).diff().value_counts().head())
print("Z02 interval counts:\n", pd.Series(t_z02).diff().value_counts().head())

#Check that Z01 and Z02 timestamps line up
common = t_z01.intersection(t_z02)
print(f"Z01: {len(t_z01)}, Z02: {len(t_z02)}, common timestamps: {len(common)}")
print("Only in Z01:", len(t_z01.difference(t_z02)), "| Only in Z02:", len(t_z02.difference(t_z01)))



#########################################################################################
# Align Z01, Z02 and M2 onto one common 10-minute grid
# Z02 is already on 10-min stamps; Z01 is ~30-min with irregular stamps (e.g. 21:39:46),
# so snap Z01 to the nearest 10 min. M2 resampling uses left-edge labels.
def valid_heights(da, hdim, min_count=1):
    counts = da.notnull().sum('time').to_series()
    return counts[counts >= min_count]

z01_valid = valid_heights(ds_z01['WS'], 'height')
z02_valid = valid_heights(ds_z02['wind_speed'], 'distance')
print("Z01 heights with wind speed data (height m: valid samples):")
print(z01_valid.to_string())
print("Z02 heights with wind speed data (height m: valid samples):")
print(z02_valid.to_string())
print("Z01 valid heights:", list(z01_valid.index.astype(int)))
print("Z02 valid heights:", list(z02_valid.index.astype(int)))

def snap_to_grid(ds, freq='10min'):
    new_t = pd.DatetimeIndex(ds.get_index('time')).round(freq)
    ds = ds.assign_coords(time=new_t)
    return ds.isel(time=~ds.get_index('time').duplicated())

ds_z01_g = snap_to_grid(ds_z01[['WS']])
ds_z02_g = snap_to_grid(ds_z02[['wind_speed']])
grid = pd.date_range(min(ds_z01_g.time.min().values, ds_z02_g.time.min().values),
                     max(ds_z01_g.time.max().values, ds_z02_g.time.max().values),
                     freq='10min').ceil('10min')
ds_z01_g = ds_z01_g.reindex(time=grid)
ds_z02_g = ds_z02_g.reindex(time=grid)
m2_g = ds_m2_10min.set_index('datetime_utc').reindex(grid).rename_axis('time')

for name, idx in [('Z01 (snapped)', ds_z01_g.get_index('time')), ('Z02', ds_z02_g.get_index('time')),
                  ('M2 10-min', m2_g.index)]:
    print(f"{name}: minutes%10 all 0 = {bool(np.all(idx.minute % 10 == 0))}, "
          f"seconds all 0 = {bool(np.all(idx.second == 0))}, "
          f"interval counts = {dict(pd.Series(idx).diff().value_counts().head(3))}")
z01_has = ds_z01_g['WS'].notnull().any('height').to_series()
z02_has = ds_z02_g['wind_speed'].notnull().any('distance').to_series()
m2_has = m2_g.notna().any(axis=1)
print("Timestamps with data -> Z01:", z01_has.sum(), "Z02:", z02_has.sum(), "M2:", m2_has.sum())
print("Z01 & Z02:", (z01_has & z02_has).sum(), "| M2 & Z02:", (m2_has & z02_has).sum(),
      "| M2 & Z01:", (m2_has & z01_has).sum(), "| all three:", (m2_has & z01_has & z02_has).sum())

###################################################################################
#create a frequency histogram with a weibull fit line for wind speed for
## 10m wind speed from the M2 dataset (blue histogram, with red Weibull fit line)
##50 m wind speed from the M2 and the Z02 dataset (green M2 histogram w/ alpha=0.6, blue Z02 histogram w/ alpha=0.6, with red Weibull fit line, ls "-", for the weibul fit from the M2 data, ls "--" for the weibull foit from the Z02 data)
## 80 m wind speed from the M2 and the Z02 dataset (red M2 histogram w/ alpha=0.6, purple Z02 histogram w/ alpha=0.6, with red Weibull fit line, ls "-", for the weibul fit from the M2 data, ls "--" for the weibull foit from the Z02 data)
## 200 m wind speed from the Z01 dataset (organge histogram, with red Weibull fit line, ls "-", for the weibull fit from the Z01 data)
## 500 m wind speed from the Z01 dataset (purple histogram, with red Weibull fit line, ls "-", for the weibull fit from the Z01 data)

desired_heights = [10, 50, 80, 200, 500]  # metres

def m2_ws(h):
    return ds_m2_10min[f'Avg Wind Speed @ {h}m [m/s]'].to_numpy()

# Z01 heights are named 'height'; Z02 heights are named 'distance' and start at 40 m
# with 20 m spacing, so 50 m is linearly interpolated between 40 m and 60 m.
def z01_ws(h):
    return ds_z01['WS'].sel(height=h).to_numpy()

def z02_ws(h):
    da = ds_z02['wind_speed']
    if h in da['distance'].values:
        return da.sel(distance=h).to_numpy()
    return da.interp(distance=h).to_numpy()

# (height, [(label, data, histogram colour, linestyle for Weibull fit)])
panels = [
    (10,  [(f'M2, n = {np.isfinite(m2_ws(10)).sum()}', m2_ws(10), 'blue', '-')]),
    (50,  [(f'M2, n = {np.isfinite(m2_ws(50)).sum()}', m2_ws(50), 'green', '-'), (f'Z02(WindCube), n = {np.isfinite(z02_ws(50)).sum()}', z02_ws(50), 'blue', '--')]),
    (80,  [(f'M2, n = {np.isfinite(m2_ws(80)).sum()}', m2_ws(80), 'red', '-'), (f'Z02(WindCube), n = {np.isfinite(z02_ws(80)).sum()}', z02_ws(80), 'purple', '--')]),
    (200, [(f'Z01(Halo), n = {np.isfinite(z01_ws(200)).sum()}', z01_ws(200), 'orange', '-')]),
    (500, [(f'Z01(Halo), n = {np.isfinite(z01_ws(500)).sum()}', z01_ws(500), 'purple', '-')]),
]

def plot_weibull_histogram(data, ax, bins=30, color='blue', label=None, ls='-'):
    data = data[np.isfinite(data)]
    data = data[data > 0]  # Weibull with floc=0 needs positive values
    shape, loc, scale = weibull_min.fit(data, floc=0)
    ax.hist(data, bins=bins, density=True, alpha=0.6, color=color, label=f'{label} data')
    x = np.linspace(0, data.max(), 200)
    ax.plot(x, weibull_min.pdf(x, shape, loc, scale), color='red', ls=ls, lw=2,
            label=f'{label} Weibull (k={shape:.2f}, c={scale:.2f})')

# # Jan1 - Oct 31 2026, one subplot per height
fig, axes = plt.subplots(3, 2, figsize=(12, 11), sharex=True, sharey=True,
                         constrained_layout=True)
axes = axes.ravel()
for ax, (h, series) in zip(axes, panels):
    for label, data, color, ls in series:
        plot_weibull_histogram(data, ax, color=color, label=label, ls=ls)
    ax.set_title(f'{h} m', fontsize=13, loc='left')
    ax.legend(fontsize=9, loc='upper right', frameon=False)
    ax.xaxis.set_major_locator(plt.MultipleLocator(2))
    ax.tick_params(labelbottom=True)
for ax in axes[len(panels):]:
    ax.set_visible(False)
axes[-1].set_visible(False)
fig.supxlabel('Wind speed (m/s)')
fig.supylabel('Frequency density')
fig.suptitle('Wind speed distributions, Jan 1 - Oct 31 2026')
for ax in axes:
    ax.grid(True, which='both', linestyle='--', linewidth=0.5, alpha=0.7)
plt.tight_layout()
plt.show()

################################################################################
#with the M2 and the z02 datasets, in the same 10 minitue intervals create a linear regression of the wind speed data 
# at the heights of 50 m and 80 m (in their own subplots)
fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharex=True, sharey=True,
                         constrained_layout=True)
axes = axes.ravel()
heights = [50, 80]
# Explicit alignment check between M2 (10-min resampled) and Z02
z02_idx, m2_idx = ds_z02.get_index('time'), ds_m2_10min.set_index('datetime_utc').index
print(f"M2 vs Z02: Z02 stamps present in M2 = {z02_idx.isin(m2_idx).sum()}/{len(z02_idx)}, "
      f"offsets (min) all 0 = {bool(np.all(z02_idx.minute % 10 == 0))}, "
      f"M2 grid step = {m2_idx.to_series().diff().mode().iloc[0]}, "
      f"Z02 grid step = {z02_idx.to_series().diff().mode().iloc[0]}")
for ax, h in zip(axes, heights):
    # Both series are on the same exact 10-min UTC grid, so pair by exact timestamp
    m2_series = ds_m2_10min.set_index('datetime_utc')[f'Avg Wind Speed @ {h}m [m/s]']
    da = ds_z02_g['wind_speed']
    da = da.sel(distance=h) if h in da['distance'].values else da.interp(distance=h)
    z02_series = da.to_series()
    paired = pd.concat([m2_series.rename('m2'), z02_series.rename('z02')],
                       axis=1, join='inner').replace([np.inf, -np.inf], np.nan).dropna()
    print(f"{h} m: {len(paired)} matched 10-min points")
    m2_data = paired['m2'].to_numpy()
    z02_data = paired['z02'].to_numpy()
    slope, intercept, r_value, p_value, std_err = linregress(m2_data, z02_data)
    ax.scatter(m2_data, z02_data, alpha=0.6, label='Data (10-min matched)')
    x = np.linspace(m2_data.min(), m2_data.max(), 100)
    ax.plot(x, intercept + slope * x, 'r-', label=f'Fit: y={slope:.2f}x+{intercept:.2f}\nR²={r_value**2:.2f}')
    ax.set_title(f'{h} m', fontsize=13, loc='left')
    ax.set_xlabel('M2 wind speed (m/s)')
    ax.set_ylabel('Z02 (WindCube) wind speed (m/s)')
    ax.legend(fontsize=9, loc='upper left', frameon=False)
    ax.grid(True, which='both', linestyle='--', linewidth=0.5, alpha=0.7)
plt.tight_layout()
plt.show()

###################################################################################################################
# do the same linear regession analysis but for wind speed between Z01 and Z02 at the heights of 100 m and 200m 
#also double-check that the time interval between the Z01 and Z02 datasets is consistent (10 minutes) 
t_diff = np.diff(t_z01) / np.timedelta64(1, 'm')
if not np.all(t_diff == 10):
    print("Warning: Z01 raw time intervals are not a consistent 10 minutes (~30 min, irregular); snapped to the 10-min grid above")
t_diff = np.diff(t_z02) / np.timedelta64(1, 'm')
if not np.all(t_diff == 10):
    print("Warning: Z02 time intervals are not consistent 10 minutes")

# Linear regression analysis for Z01 vs Z02 at 100 m and 200 m
fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharex=True, sharey=True,
                         constrained_layout=True)
axes = axes.ravel()
# Z01 has no valid data at 100 m (lowest valid gate is 120 m), so 120 m replaces 100 m.
heights = [120, 200]
for ax, h in zip(axes, heights):
    # Both datasets are now on the same exact 10-min grid, so pair by exact timestamp
    z01_series = ds_z01_g['WS'].sel(height=h).to_series()
    z02_series = ds_z02_g['wind_speed'].sel(distance=h).to_series()
    print(f"{h} m: valid Z01 = {z01_series.notna().sum()}, valid Z02 = {z02_series.notna().sum()}")
    paired = pd.concat([z01_series.rename('z01'), z02_series.rename('z02')],
                       axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    print(f"{h} m: {len(paired)} matched 10-min points")
    if paired.empty:
        ax.set_title(f'{h} m: no overlapping valid data', fontsize=13, loc='left')
        continue
    z01_data = paired['z01'].to_numpy()
    z02_data = paired['z02'].to_numpy()
    slope, intercept, r_value, p_value, std_err = linregress(z01_data, z02_data)
    ax.scatter(z01_data, z02_data, alpha=0.6, label='Data (10-min matched)')
    x = np.linspace(z01_data.min(), z01_data.max(), 100)
    ax.plot(x, intercept + slope * x, 'r-', label=f'Fit: y={slope:.2f}x+{intercept:.2f}\nR²={r_value**2:.2f}')
    ax.set_title(f'{h} m', fontsize=13, loc='left')
    ax.set_xlabel('Z01(Halo) wind speed (m/s)')
    ax.set_ylabel('Z02(WindCube) wind speed (m/s)')
    ax.legend(fontsize=9, loc='upper left', frameon=False)
    ax.grid(True, which='both', linestyle='--', linewidth=0.5, alpha=0.7)
plt.tight_layout()
plt.show()

#############################################################################################
# Merge the gridded Z01 and Z02 datasets using a common height dimension.
# Heights are outer-joined so both instruments retain their full ranges.
common_time = ds_z01_g.indexes['time'].intersection(ds_z02_g.indexes['time'])
ds_z01_common = ds_z01_g.sel(time=common_time).rename({'WS': 'WS_z01'})
ds_z02_common = ds_z02_g.sel(time=common_time).rename(
    {'distance': 'height', 'wind_speed': 'WS_z02'})
ds_merged = xr.merge([ds_z01_common, ds_z02_common], join='outer')

print("Merged dataset:", ds_merged)

#############################################################################################
# Separately average the original datasets onto a 30-min grid.
# The merged dataset above uses the snapped 10-min grid.
z01_30 = ds_z01.resample(time='30min').mean()

#Z02: only keep the wind speed profile, use the same dimension/variable naming as Z01
z02_ws = ds_z02[['wind_speed']].rename({'distance': 'height', 'wind_speed': 'WS_z02'})
z02_30 = z02_ws.resample(time='30min').mean()
z01_30 = z01_30.rename({'WS': 'WS_z01'})

print("Z01 30-min grid:", z01_30.sizes)
print("Z02 30-min grid:", z02_30.sizes)


# WITH THE merged dataset, start to make a mean wind speed profiles for the diurnal cycle on a month to month basis
# group the merged dataset by month and hour to calculate the mean wind speed profiles
ds_merged = ds_merged.assign_coords(month=('time', ds_merged['time'].dt.month.values),
                                    hour=('time', ds_merged['time'].dt.hour.values))
#combine Z01 and Z02 at every time step first (average where both exist, otherwise whichever exists)
ds_merged['WS_comb'] = xr.concat([ds_merged['WS_z01'], ds_merged['WS_z02']],
                                 dim='src').mean('src', skipna=True)
#then, for each month and hour of day, average over all days of that month at that hour (per height)
mean_wind_profiles = (ds_merged.groupby(['month', 'hour']).mean(dim='time'))
print("Mean wind speed profiles (month x hour x height):")
print(mean_wind_profiles)

#overall mean profile per height, and a quick comparison plot
overall = ds_merged[['WS_z01', 'WS_z02']].mean(dim='time')

# MONTHLY DIURNAL CYCLE PANELS: color = mean wind speed (hour x height)
#combined profile WS_comb is computed per time step above
ws_var = 'WS_comb'
max_height = 500   #m AGL upper limit of the plots
months = [m for m in range(1, 11) if m in mean_wind_profiles['month'].values]
min_count = 10   #points with fewer than this many valid samples in the month/hour average are left blank
counts = ds_merged['WS_comb'].groupby(['month', 'hour']).count(dim='time')
ws_masked = mean_wind_profiles[ws_var].where(counts >= min_count)
#tight color scale from the data that remains
#vmin = float(np.floor(ws_masked.min()))
vmin = 3 # set minimum wind speed for color scale
# vmax = float(np.ceil(ws_masked.max()))
vmax = 10 # set maximum wind speed for color scale
levels = np.linspace(vmin, vmax, 15)   #contourf ignores vmin/vmax unless levels are given

# Pair the two height ranges for each month in a single figure.
max_height_extended = 2000   #m AGL upper limit for extended plots
ncols = min(6, len(months))
nmonth_rows = int(np.ceil(len(months) / ncols))
fig, axes = plt.subplots(2 * nmonth_rows, ncols,
                         figsize=(3 * ncols, 7 * nmonth_rows),
                         sharex=True, sharey='row', squeeze=False, layout='constrained')
for index in range(nmonth_rows * ncols):
    row, col = divmod(index, ncols)
    if index >= len(months):
        axes[2 * row, col].set_visible(False)
        axes[2 * row + 1, col].set_visible(False)
        continue
    month = months[index]
    month_name = pd.Timestamp(2026, month, 1).strftime('%B')
    for offset, height_limit in enumerate((max_height, max_height_extended)):
        ax = axes[2 * row + offset, col]
        ax.set_title(f'{month_name} (0-{height_limit} m)', fontsize=11, loc='left')
        prof = ws_masked.sel(month=month, height=slice(0, height_limit)).transpose('height', 'hour')
        hrs, hts = prof['hour'].values, prof['height'].values
        pcm = ax.contourf(hrs, hts, prof.values, levels=levels, cmap='viridis', extend='both')
        ax.contour(hrs, hts, prof.values, levels=levels, colors='k', linewidths=0.5, alpha=0.5)
        ax.set_xticks([0, 6, 12, 18])
        ax.set_ylim(0, height_limit)
        if col == 0:
            ax.set_ylabel('Height (m AGL)')
        if offset == 1:
            ax.tick_params(labelbottom=True)
            ax.set_xlabel('Time (UTC)')
fig.colorbar(pcm, ax=axes, location='bottom', shrink=0.5, aspect=40, pad=0.03,
             label='Mean wind speed (m/s)')
fig.suptitle('2026 Monthly Diurnal Cycle of Mean Wind Speed from Combined lidar Z01(Halo) and Z02(WindCube)', fontsize=12)
plt.show()
#################################################################################
# Combined Z01 and Z02 wind speed and direction, 00:00-23:00 UTC May 7.
# Use the existing 10-minute grid. Set the height limits to 40 and 300
# to show the original lower range, or 0 and 500 for the full Z01 range.
may7_min_height = 0   # m AGL
may7_max_height = 500   # m AGL
may7_start = pd.Timestamp('2026-05-07 00:00:00')
may7_end = pd.Timestamp('2026-05-07 23:00:00')
may7_max_gap = pd.Timedelta(minutes=40)
may7_z01_speed = ds_merged['WS_z01'].sel(
    time=slice(may7_start - may7_max_gap, may7_end + may7_max_gap),
    height=slice(may7_min_height, may7_max_height)).transpose('time', 'height').compute()
if may7_z01_speed.sel(time=slice(may7_start, may7_end)).sizes['time'] == 0:
    raise ValueError("No observations are available from 00:00 UTC through 23:00 UTC on May 7, 2026.")

# Interpolate only between Z01 readings within the selected maximum gap.
def interpolate_z01(series, max_gap):
    observed_times = pd.Series(series.index, index=series.index).where(series.notna())
    gap = observed_times.bfill() - observed_times.ffill()
    return series.interpolate(method='time', limit_area='inside').where(
        series.notna() | (gap <= max_gap))

may7_z01_interpolated = xr.DataArray(
    may7_z01_speed.to_pandas().apply(interpolate_z01, max_gap=may7_max_gap))
may7_z01_interpolated = may7_z01_interpolated.sel(time=slice(may7_start, may7_end))
may7_z02_speed = ds_merged['WS_z02'].sel(
    time=may7_z01_interpolated.time, height=may7_z01_interpolated.height).compute()
may7_speed = xr.concat([may7_z01_interpolated, may7_z02_speed],
                       dim='instrument').mean('instrument', skipna=True)

# Snap directions using the same rule as wind speed, then align both instruments
# by time and height. Circular averaging handles directions around 0/360 degrees.
may7_z01_wd = snap_to_grid(ds_z01[['WD']])['WD'].reindex(
    time=may7_speed.time, height=may7_speed.height)
may7_z02_wd = snap_to_grid(ds_z02[['wind_direction']]).rename(
    {'distance': 'height'})['wind_direction'].reindex(
        time=may7_speed.time, height=may7_speed.height)
may7_directions = xr.concat([may7_z01_wd, may7_z02_wd], dim='instrument')
may7_sin = np.sin(np.deg2rad(may7_directions)).sum('instrument', skipna=True)
may7_cos = np.cos(np.deg2rad(may7_directions)).sum('instrument', skipna=True)
may7_direction = (np.rad2deg(np.arctan2(may7_sin, may7_cos)) % 360).where(
    np.hypot(may7_sin, may7_cos) > 1e-10).compute()

may7_has_data = may7_speed.notnull().any('time') | may7_direction.notnull().any('time')
may7_heights = may7_speed.height.where(may7_has_data, drop=True).to_numpy()
if may7_heights.size == 0:
    raise ValueError(f"No wind speed or direction data are available at {may7_min_height}-{may7_max_height} m during the requested time range.")

may7_fig, (may7_ax1, may7_ax2) = plt.subplots(2, 1, figsize=(15, 8), sharex=True, layout='constrained')
may7_heatmap = may7_ax1.pcolormesh(
    may7_speed.time.to_numpy(), may7_speed.height.to_numpy(),
    may7_speed.transpose('height', 'time').to_numpy(), shading='nearest', cmap='viridis')
may7_norm = plt.Normalize(vmin=may7_min_height, vmax=may7_max_height)
may7_cmap = plt.get_cmap('coolwarm')
for height in may7_heights:
    color = may7_cmap(may7_norm(height))
    may7_ax2.plot(may7_direction.time.to_numpy(), may7_direction.sel(height=height).to_numpy(), color=color, marker='.')    

may7_ax1.set_ylabel('Height (m AGL)')
may7_ax1.set_ylim(may7_min_height, may7_max_height)
may7_ax1.set_title('Combined Z01(Halo) and Z02(WindCube) wind speed and direction, May 7, 2026 (UTC)\n'
                   f'Z01(Halo) wind speed interpolated across gaps up to {may7_max_gap / pd.Timedelta(minutes=1):g} minutes')
may7_ax2.set_ylabel('Wind direction (degrees)')
may7_ax2.set_xlabel('Time (UTC)')
may7_ax2.set_ylim(0, 560)
may7_ax2.set_yticks([0, 90, 180, 270, 360, 450])
may7_ax2.xaxis.set_major_locator(mdates.HourLocator(interval=3))
may7_ax2.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M'))
for ax in (may7_ax1, may7_ax2):
    ax.grid(True, alpha=0.3)
may7_ax1.set_xlim(may7_start, may7_end)
may7_fig.colorbar(may7_heatmap, ax=may7_ax1, label='Wind speed (m/s)')
may7_fig.colorbar(plt.cm.ScalarMappable(norm=may7_norm, cmap=may7_cmap),
                  ax=may7_ax2, label='Height (m AGL)')

plt.show()
## Make sure that it inludes the height of wind speed  and direction for both instruments.
print("Available heights (m AGL):")
# print("Z01 wind speed:", ds_z01['WS'].height.to_numpy())
# print("Z01 wind direction:", ds_z01['WD'].height.to_numpy())
# print("Z02 wind speed:", ds_z02['wind_speed'].distance.to_numpy())
# print("Z02 wind direction:", ds_z02['wind_direction'].distance.to_numpy())
########################################################################
# Do the same analysis but for July 23-29, 2026 (UTC).
# The dataset's time coordinates are timezone-naive but represent UTC.
jul23_start = pd.Timestamp('2026-07-23 00:00:00')
jul23_end = pd.Timestamp('2026-07-30 00:00:00')  # exclusive
jul23_min_height = 0
jul23_max_height = 500
jul23_max_gap = pd.Timedelta(minutes=40)
jul23_last_time = jul23_end - pd.Timedelta(minutes=10)

jul23_z01_speed = ds_merged['WS_z01'].sel(
    time=slice(jul23_start - jul23_max_gap, jul23_last_time + jul23_max_gap),
    height=slice(jul23_min_height, jul23_max_height)).transpose('time', 'height').compute()
if jul23_z01_speed.sel(time=slice(jul23_start, jul23_last_time)).sizes['time'] == 0:
    raise ValueError("No observations are available from July 23 through July 29, 2026 (UTC).")

jul23_z01_interpolated = xr.DataArray(
    jul23_z01_speed.to_pandas().apply(interpolate_z01, max_gap=jul23_max_gap))
jul23_z01_interpolated = jul23_z01_interpolated.sel(time=slice(jul23_start, jul23_last_time))
jul23_z02_speed = ds_merged['WS_z02'].sel(
    time=jul23_z01_interpolated.time, height=jul23_z01_interpolated.height).compute()
jul23_speed = xr.concat([jul23_z01_interpolated, jul23_z02_speed],
                        dim='instrument').mean('instrument', skipna=True)

# Snap directions using the same rule as wind speed, then align both instruments
# by time and height. Circular averaging handles directions around 0/360 degrees.
jul23_z01_wd = snap_to_grid(ds_z01[['WD']])['WD'].reindex(
    time=jul23_speed.time, height=jul23_speed.height)
jul23_z02_wd = snap_to_grid(ds_z02[['wind_direction']]).rename(
    {'distance': 'height'})['wind_direction'].reindex(
        time=jul23_speed.time, height=jul23_speed.height)
jul23_directions = xr.concat([jul23_z01_wd, jul23_z02_wd], dim='instrument')
jul23_sin = np.sin(np.deg2rad(jul23_directions)).sum('instrument', skipna=True)
jul23_cos = np.cos(np.deg2rad(jul23_directions)).sum('instrument', skipna=True)
jul23_direction = (np.rad2deg(np.arctan2(jul23_sin, jul23_cos)) % 360).where(
    np.hypot(jul23_sin, jul23_cos) > 1e-10).compute()

jul23_has_data = jul23_speed.notnull().any('time') | jul23_direction.notnull().any('time')
jul23_heights = jul23_speed.height.where(jul23_has_data, drop=True).to_numpy()
if jul23_heights.size == 0:
    raise ValueError(f"No wind speed or direction data are available at {jul23_min_height}-{jul23_max_height} m during the requested time range.")

jul23_fig, (jul23_ax1, jul23_ax2) = plt.subplots(2, 1, figsize=(15, 8), sharex=True, layout='constrained')
jul23_heatmap = jul23_ax1.pcolormesh(
    jul23_speed.time.to_numpy(), jul23_speed.height.to_numpy(),
    jul23_speed.transpose('height', 'time').to_numpy(), shading='nearest', cmap='viridis')
jul23_norm = plt.Normalize(vmin=jul23_min_height, vmax=jul23_max_height)
jul23_cmap = plt.get_cmap('coolwarm')
for height in jul23_heights:
    color = jul23_cmap(jul23_norm(height))
    jul23_ax2.plot(jul23_direction.time.to_numpy(), jul23_direction.sel(height=height).to_numpy(), color=color, marker='.')

jul23_ax1.set_ylabel('Height (m AGL)')
jul23_ax1.set_ylim(jul23_min_height, jul23_max_height)
jul23_ax1.set_title('Combined Z01 and Z02 wind speed and direction, July 23-29, 2026 (UTC)\n'
                    f'Z01 wind speed interpolated across gaps up to {jul23_max_gap / pd.Timedelta(minutes=1):g} minutes')
jul23_ax2.set_ylabel('Wind direction (degrees)')
jul23_ax2.set_xlabel('Time (UTC)')
jul23_ax2.set_ylim(0, 560)
jul23_ax2.set_yticks([0, 90, 180, 270, 360, 450])
jul23_ax2.xaxis.set_major_locator(mdates.DayLocator())
jul23_ax2.xaxis.set_major_formatter(mdates.DateFormatter('%b %d'))
for ax in (jul23_ax1, jul23_ax2):
    ax.grid(True, alpha=0.3)
jul23_ax1.set_xlim(jul23_start, jul23_end)
jul23_fig.colorbar(jul23_heatmap, ax=jul23_ax1, label='Wind speed (m/s)')
jul23_fig.colorbar(plt.cm.ScalarMappable(norm=jul23_norm, cmap=jul23_cmap),
                  ax=jul23_ax2, label='Height (m AGL)')

plt.show()