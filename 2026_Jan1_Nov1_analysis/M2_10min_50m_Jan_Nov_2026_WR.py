#import necessary libraries
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import xarray as xr
import os
import re 
import glob
import scipy.stats as stats
from scipy.stats import alpha, gaussian_kde, norm, weibull_min, multivariate_normal
import matplotlib.dates as mdates
import matplotlib.colors as mcolors
from matplotlib.patches import Ellipse, Patch
from matplotlib.path import Path
from windrose import WindroseAxes

##########################################
# Pull the 1-min wind speed and direction data from the M2 twoer at 50m for Jan-Nov 2026

dp_m2 ="C:/Users/kwilde/OneDrive - NLR/Documents"
file_path_m2 = f"{dp_m2}/2026_M2_1min_Jan1_Nov1_WindSpDir_Datapull.xlsx"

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
    'Avg Wind Speed @ 50m [m/s]',
    'Avg Wind Speed (std dev) @ 50m [m/s]',
    'Avg Wind Direction @ 50m [deg]',
    'Avg Wind Direction (std dev) @ 50m [deg]',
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

##############################################################
# Resample into 10-minute intervals using the mean of the filtered data.
ds_m2_10min = (
    ds_m2_filtered
    .set_index('datetime_utc')
    .resample('10min')
    .mean(numeric_only=True)
    .reset_index()
)
print("Number of data points in 10-minute dataset:", len(ds_m2_10min))
print(ds_m2_10min.head())

##########################################################
#Make the Wind Rose plot at 50 m for the 10-minute resampled dataset. 

SPEED_BINS = np.arange(0, 26, 2) #fixed speed bins in 2 m/s increments by all months
RMAX = ds_m2_10min['Avg Wind Speed @ 50m [m/s]'].max()

fig = plt.figure(figsize=(13, 13))
gs = fig.add_gridspec(4, 3, wspace=0.3, hspace=0.3)
for i, month in enumerate(range(1, 11)):
    mask = (ds_m2_10min['datetime_utc'].dt.month == month) & ds_m2_10min['Avg Wind Direction @ 50m [deg]'].notna() & ds_m2_10min['Avg Wind Speed @ 50m [m/s]'].notna()
    ax = WindroseAxes(fig, gs[i // 3, i % 3].get_position(fig))
    fig.add_axes(ax)
    ax.bar(ds_m2_10min.loc[mask, 'Avg Wind Direction @ 50m [deg]'], ds_m2_10min.loc[mask, 'Avg Wind Speed @ 50m [m/s]'], normed=True, opening=0.8, edgecolor='white', bins=SPEED_BINS)
    ax.set_ylim(0, RMAX)
    ax.set_rgrids(np.linspace(0, RMAX, 5)[1:], labels=[f'{r:.0f}%' for r in np.linspace(0, RMAX, 5)[1:]])
    ax.set_title(f'Month {month}, n = {mask.sum()}', pad=2.5)
    if i == 0:
        ax.set_legend(title='Wind Speed [m/s]', loc='best', bbox_to_anchor=(-0.3, 1.0))
fig.suptitle('M2 (10-min) Wind Rose at 50m - Monthly (Jan1-Oct31 2026, common scale)')
plt.tight_layout()
plt.show()