#import necessary libraries
from webbrowser import get

import numpy as np
import xarray as xr
import matplotlib.pyplot as plt
import matplotlib.animation as animation
import pandas as pd 
import matplotlib.dates as mdates
import matplotlib.colors as mcolors
from matplotlib.collections import LineCollection
from matplotlib.patches import Ellipse, Patch
import scipy.stats as stats
from scipy.stats import gaussian_kde, norm, weibull_min, multivariate_normal
import os
import glob 
import re
import seaborn as sns


####################################################################
#Pulling the M2 1-Minute for wind speed and direction at 50m 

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

################################################################################
# Now the we have the data pulled and filterewd, we can now proceed with further analysis on the filtered dataset.
# Identify high wind speed and direction variability using the standard deviation columns.
wind_speed_std = ds_m2_filtered['Avg Wind Speed (std dev) @ 50m [m/s]']
wind_direction_std = ds_m2_filtered['Avg Wind Direction (std dev) @ 50m [deg]']
wind_speed_threshold = 2 * wind_speed_std.rolling(window = 60).mean()
wind_direction_threshold = 2 * wind_direction_std.rolling(window = 60).mean()
# Rolling thresholds are Series. Windows that are incomplete, non-finite or average
# to zero have no meaningful threshold, so mark them missing (flags False, score NaN).
wind_speed_threshold = wind_speed_threshold.where(np.isfinite(wind_speed_threshold) & (wind_speed_threshold > 0))
wind_direction_threshold = wind_direction_threshold.where(np.isfinite(wind_direction_threshold) & (wind_direction_threshold > 0))
if wind_speed_threshold.isna().all() or wind_direction_threshold.isna().all():
    raise ValueError("No valid rolling wind standard-deviation thresholds were found.")
print("Rows without a valid threshold (speed, direction):",
      wind_speed_threshold.isna().sum(), wind_direction_threshold.isna().sum())

ds_m2_filtered['drastic_wind_speed_change'] = wind_speed_std > wind_speed_threshold
ds_m2_filtered['drastic_wind_direction_change'] = wind_direction_std > wind_direction_threshold

# Divide each observation's standard deviations by their respective thresholds
# (twice the corresponding column mean). The smaller ratio is the joint score,
# so a large value in one variable cannot compensate for a small value in the other.
# A score above 1 means both thresholds are exceeded in the same observation.
# For example, ratios of 3 and 0.5 give a score of 0.5, not a simultaneous peak.
# Missing inputs yield a missing score. This is not covariance or correlation,
# and measures within-observation variability, not change between consecutive minutes.
# ds_m2_filtered['combined_WinSpDir_change'] = np.minimum(
#     wind_speed_std / wind_speed_threshold,
#     wind_direction_std / wind_direction_threshold,
# )
##########################################
# Another method to try to quantify the joint wind speed and direction (vector) strength of change
# Is by using a 2D Euclidean vector step-change magnitude, combining the wind speed and direction changes.
# The 2D Euclidean vector-step change equation, describes how a point or object moves from an intial position to a new position 
# in a 2D plane over a single discrete step (time)
# For a minute by minute analysis, compute the vector difference between consecutive wind observations.

# convert the the wind speed and direction rows into u,v components, 
# u = East west , v = North- south axes:

u_vec = ds_m2_filtered['Avg Wind Speed @ 50m [m/s]'] * np.sin(np.deg2rad(ds_m2_filtered['Avg Wind Direction @ 50m [deg]']))
v_vec = ds_m2_filtered['Avg Wind Speed @ 50m [m/s]'] * np.cos(np.deg2rad(ds_m2_filtered['Avg Wind Direction @ 50m [deg]']))

u_step_change = u_vec.diff()
v_step_change = v_vec.diff()
vector_comb_change = np.sqrt(u_step_change**2 + v_step_change**2)
# Only consecutive minutes are a valid step; steps across data gaps are set to NaN.
vector_comb_change = vector_comb_change.where(ds_m2_filtered['datetime_utc'].diff() == pd.Timedelta(minutes=1))
ds_m2_filtered['vector_comb_change'] = vector_comb_change

vector_chang_thres = vector_comb_change.mean() + 2 * vector_comb_change.std()
ds_m2_filtered['vector_shift_event'] = vector_comb_change > vector_chang_thres

# Get the absolute value of the change of the wind speed and direction 
abs_ws_chng = ds_m2_filtered['Avg Wind Speed @ 50m [m/s]'].diff().abs()
abs_wd_chng = ds_m2_filtered['Avg Wind Direction @ 50m [deg]'].diff().abs()
ds_m2_filtered['abs_ws_chng'] = abs_ws_chng
ds_m2_filtered['abs_wd_chng'] = abs_wd_chng

########################################## 
# To double check if the combine column values make sense, 
# we can make a time sereis plot of the wind speed, direction, and the combined wind change
#in UTC 
import matplotlib.pyplot as plt

datetime_utc = ds_m2_filtered['datetime_utc'].to_numpy()
gap_indices = np.flatnonzero(np.diff(datetime_utc) > np.timedelta64(1, 'm')) + 1
plot_datetime = np.insert(datetime_utc, gap_indices, datetime_utc[gap_indices])

fig, (ax1, ax2, ax3, ax4, ax5) = plt.subplots(5, 1, figsize=(15, 16), sharex=True, constrained_layout=True)
ax1.plot(plot_datetime, np.insert(ds_m2_filtered['Avg Wind Speed @ 50m [m/s]'].to_numpy(dtype=float, na_value=np.nan), gap_indices, np.nan), color='blue', label='Wind Speed @ 50m')
ax1.set_xlabel('Datetime (UTC)')
ax1.set_ylabel('Wind Speed (m/s)')
ax1.set_title('Wind Speed @ 50m')
ax1.legend()

ax2.plot(plot_datetime, np.insert(ds_m2_filtered['Avg Wind Direction @ 50m [deg]'].to_numpy(dtype=float, na_value=np.nan), gap_indices, np.nan), color='red', label='Wind Direction @ 50m')
ax2.set_xlabel('Datetime (UTC)')
ax2.set_ylabel('Wind Direction (deg)')
ax2.set_title('Wind Direction @ 50m')
ax2.legend()

ax3.plot(plot_datetime, np.insert(wind_speed_std.to_numpy(dtype=float, na_value=np.nan), gap_indices, np.nan), color='blue', label='Wind Speed Standard Deviation')
ax3.plot(plot_datetime, np.insert(wind_speed_threshold.to_numpy(dtype=float, na_value=np.nan), gap_indices, np.nan), color='black', alpha=0.5, linestyle='--', label='Rolling threshold (60 min x rolling mean, m/s)')
ax3.set_ylabel('Speed std dev (m/s)')
ax3.legend()

ax4.plot(plot_datetime, np.insert(wind_direction_std.to_numpy(dtype=float, na_value=np.nan), gap_indices, np.nan), color='red', label='Wind Direction Standard Deviation')
ax4.plot(plot_datetime, np.insert(wind_direction_threshold.to_numpy(dtype=float, na_value=np.nan), gap_indices, np.nan), color='black', alpha=0.5, linestyle='--', label='Rolling threshold (60 min x rolling mean, degrees)')
ax4.set_ylabel('Direction std dev (deg)')
ax4.legend()

ax5.plot(plot_datetime, np.insert(vector_comb_change.to_numpy(dtype=float, na_value=np.nan), gap_indices, np.nan), color='purple', linewidth=0.8, label='2D vector step change')
ax5.axhline(vector_chang_thres, color='black', linestyle='--', label=f'Threshold (mean + 2 std): {vector_chang_thres:.2f} m/s')
ax5.set_xlabel('Datetime (UTC)')
ax5.set_ylabel('Vector step change (m/s)')
ax5.legend()

plt.show()

##############################################################################
# With the joint variability score for wind speed and direction, we can now also 
# identify periods where both wind speed and direction exhibit significant variability.
# This can be useful for detecting turbulent conditions or rapid changes in wind patterns.

# we can create an output .csv file containg the UTC time, the wind speed, direction, their stds, and the joint variability score.
output_df = pd.DataFrame({
    'datetime_utc': ds_m2_filtered['datetime_utc'],
    'wind_speed': ds_m2_filtered['Avg Wind Speed @ 50m [m/s]'],
    'abs_ws_chng': ds_m2_filtered['abs_ws_chng'],
    'wind_direction': ds_m2_filtered['Avg Wind Direction @ 50m [deg]'],
    'abs_wd_chng': ds_m2_filtered['abs_wd_chng'],
    'wind_speed_std': wind_speed_std,
    'wind_direction_std': wind_direction_std,
    'vector_comb_change': ds_m2_filtered['vector_comb_change'],
    'vector_shift_event': ds_m2_filtered['vector_shift_event']
})

csv_name = '2026_JanNov_1min_wind_variability.csv'
csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), csv_name)
output_df.to_csv(csv_path, index=False)

print(f'Wind variability data saved to {csv_path}')