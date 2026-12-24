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
# For the wind speed and direstion, make a spilt (negative vs positive 2-50 m Richardson number) Bi-variable KDE plot 
import seaborn as sns

# ri_col = 'Richardson Number (2-50m)'
# ri = ds_m2_filtered[ri_col]
# wind_speed = ds_m2_filtered['Avg Wind Speed @ 50m [m/s]']
# wind_direction = ds_m2_filtered['Avg Wind Direction @ 50m [deg]']

# fig, (ax_neg, ax_pos) = plt.subplots(1, 2, figsize=(14, 6), sharex=True, sharey=True)
# for ax, mask, title in (
#     (ax_neg, ri < 0, 'Negative 2-50 m Richardson number'),
#     (ax_pos, ri > 0, 'Positive 2-50 m Richardson number'),
# ):
#     plot_data = pd.DataFrame({
#         'Wind Speed @ 50m (m/s)': wind_speed[mask],
#         'Wind Direction @ 50m (deg)': wind_direction[mask],
#     }).dropna()
#     if len(plot_data) >= 2:
#         sns.kdeplot(
#             data=plot_data, x='Wind Speed @ 50m (m/s)', y='Wind Direction @ 50m (deg)',
#             fill=True, levels=10, ax=ax,
#         )
#     ax.set_title(title)
#     ax.set_xlabel('Wind Speed @ 50m (m/s)')
# ax_neg.set_ylabel('Wind Direction @ 50m (deg)')
# plt.show()
# Build a separate hourly dataset; all five measurements must be finite in
# every minute of an hour. The original filtered minute data remains unchanged.
hourly_columns = [
    'Avg Wind Speed @ 50m [m/s]',
    'Avg Wind Direction @ 50m [deg]',
    'Avg Wind Speed (std dev) @ 50m [m/s]',
    'Avg Wind Direction (std dev) @ 50m [deg]',
    'Richardson Number (2-50m)',
]


def hourly_wind_data(minute_data):
    hourly_input = minute_data[['datetime_utc'] + hourly_columns].copy()
    finite_rows = np.isfinite(hourly_input[hourly_columns].to_numpy(dtype=float, na_value=np.nan)).all(axis=1)
    hourly_input = hourly_input.loc[finite_rows & hourly_input['datetime_utc'].notna()].set_index('datetime_utc')
    hourly_input['minute_slot'] = hourly_input.index.floor('min')
    direction_radians = np.deg2rad(hourly_input[hourly_columns[1]])
    hourly_input['direction_sin'] = np.sin(direction_radians)
    hourly_input['direction_cos'] = np.cos(direction_radians)
    hourly_groups = hourly_input.resample('1h')
    complete_hours = (hourly_groups.size() == 60) & (hourly_groups['minute_slot'].nunique() == 60)
    hourly = hourly_groups[hourly_columns + ['direction_sin', 'direction_cos']].mean().loc[complete_hours]
    resultant = np.hypot(hourly['direction_sin'], hourly['direction_cos'])
    direction = np.rad2deg(np.arctan2(hourly['direction_sin'], hourly['direction_cos'])) % 360
    direction = direction.mask(np.isclose(direction, 360, rtol=0, atol=1e-10), 0)
    hourly[hourly_columns[1]] = direction.where(resultant > 1e-12)
    return hourly.drop(columns=['direction_sin', 'direction_cos'])


ds_m2_hourly = hourly_wind_data(ds_m2_filtered)
print("Complete hourly observations for the split KDE plots:", len(ds_m2_hourly))

# Use only complete, finite observations so speed and direction stay paired.
kde_columns = [
    'Avg Wind Speed @ 50m [m/s]',
    'Avg Wind Direction @ 50m [deg]',
    'Richardson Number (2-50m)',
]
kde_data = ds_m2_hourly[kde_columns]
finite_rows = np.isfinite(kde_data.to_numpy(dtype=float, na_value=np.nan)).all(axis=1)
print("Rows excluded from the Richardson KDE due to non-finite values:", (~finite_rows).sum())
kde_data = kde_data.loc[finite_rows]

wind_speed = kde_data['Avg Wind Speed @ 50m [m/s]']
wind_direction = kde_data['Avg Wind Direction @ 50m [deg]']
richardson_number = kde_data['Richardson Number (2-50m)']

negative_Ri_mask = richardson_number < 0
# Preserve zero Richardson numbers in the nonnegative group.
positive_Ri_mask = richardson_number >= 0

# Extract paired wind speed and direction for each Ri regime.
wind_speed_negative_Ri = wind_speed[negative_Ri_mask]
wind_direction_negative_Ri = wind_direction[negative_Ri_mask]

wind_speed_positive_Ri = wind_speed[positive_Ri_mask]
wind_direction_positive_Ri = wind_direction[positive_Ri_mask]

for label, samples in (('negative', wind_speed_negative_Ri), ('nonnegative', wind_speed_positive_Ri)):
    if len(samples) < 3:
        raise ValueError(f"Cannot calculate the {label} Richardson KDE: at least 3 finite observations are required.")

# Now you can create separate KDE plots for negative and positive Ri regimes
# Example for negative Ri regime
kde_negative_Ri = gaussian_kde(np.vstack([wind_speed_negative_Ri, wind_direction_negative_Ri]))
wind_speed_grid_neg = np.linspace(wind_speed_negative_Ri.min(), wind_speed_negative_Ri.max(), 100)
wind_direction_grid_neg = np.linspace(wind_direction_negative_Ri.min(), wind_direction_negative_Ri.max(), 100)
W_neg, T_neg = np.meshgrid(wind_speed_grid_neg, wind_direction_grid_neg)
positions_neg = np.vstack([W_neg.ravel(), T_neg.ravel()])
kde_values_neg = kde_negative_Ri(positions_neg).reshape(W_neg.shape)

# Create a single figure with both subplots side-by-side
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 7), constrained_layout=True)
fig.suptitle('2D KDE of Hourly Wind Speed and Direction at 50m (Jan 1 - Nov 1 2026)')

# Negative Ri regime (left subplot)
kde_positive_Ri = gaussian_kde(np.vstack([wind_speed_positive_Ri, wind_direction_positive_Ri]))
wind_speed_grid_pos = np.linspace(wind_speed_positive_Ri.min(), wind_speed_positive_Ri.max(), 100)
wind_direction_grid_pos = np.linspace(wind_direction_positive_Ri.min(), wind_direction_positive_Ri.max(), 100)
W_pos, T_pos = np.meshgrid(wind_speed_grid_pos, wind_direction_grid_pos)
positions_pos = np.vstack([W_pos.ravel(), T_pos.ravel()])
kde_values_pos = kde_positive_Ri(positions_pos).reshape(W_pos.shape)

# Evaluate each regime's KDE at its observations, retaining the original time index.
def kde_time_series(index, negative_kde, negative_x, negative_y, positive_kde, positive_x, positive_y):
    print(f"Evaluating KDE at {len(negative_x) + len(positive_x)} observations; this may take several minutes.", flush=True)
    values = pd.Series(np.nan, index=index, dtype=float)
    values.loc[negative_x.index] = negative_kde(np.vstack([negative_x, negative_y]))
    values.loc[positive_x.index] = positive_kde(np.vstack([positive_x, positive_y]))
    return values


def minute_kde_time_series(minute_data, columns):
    data = minute_data[columns]
    finite = np.isfinite(data.to_numpy(dtype=float, na_value=np.nan)).all(axis=1)
    data = data.loc[finite]
    negative = data.loc[data[columns[2]] < 0]
    positive = data.loc[data[columns[2]] >= 0]
    for label, samples in (('negative', negative), ('nonnegative', positive)):
        if len(samples) < 3:
            raise ValueError(f"Cannot calculate the {label} minute Richardson KDE: at least 3 finite observations are required.")
    negative_kde = gaussian_kde(np.vstack([negative[columns[0]], negative[columns[1]]]))
    positive_kde = gaussian_kde(np.vstack([positive[columns[0]], positive[columns[1]]]))
    return kde_time_series(
        minute_data.index,
        negative_kde, negative[columns[0]], negative[columns[1]],
        positive_kde, positive[columns[0]], positive[columns[1]],
    )


wind_kde_time = minute_kde_time_series(ds_m2_filtered, kde_columns)

plt.sca(ax1)
ax1.scatter(wind_speed_negative_Ri, wind_direction_negative_Ri, c='blue', label='Hourly data', alpha=0.3, s=3)
filled_contours_neg = ax1.contourf(W_neg, T_neg, kde_values_neg, levels=20, cmap='viridis', alpha=0.7)
contour_lines_neg = ax1.contour(W_neg, T_neg, kde_values_neg, levels=filled_contours_neg.levels, colors='white', linewidths=0.5)
colorbar_neg = plt.colorbar(filled_contours_neg, ax=ax1)
colorbar_neg.add_lines(contour_lines_neg)
colorbar_neg.set_label('Probability density [1 / ((m/s) * deg)]')
ax1.set_xlabel('Wind Speed at 50m (m/s)')
ax1.set_ylabel('Wind Direction at 50m (deg)')
ax1.set_box_aspect(1)
ax1.legend(loc='upper left')
# Add text box for Negative Ri label
ax1.text(0.98, 0.02, 'Negative Ri', transform=ax1.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

# Positive Ri regime (right subplot)
plt.sca(ax2)
ax2.scatter(wind_speed_positive_Ri, wind_direction_positive_Ri, c='red', label='Hourly data', alpha=0.3, s=3)
filled_contours_pos = ax2.contourf(W_pos, T_pos, kde_values_pos, levels=20, cmap='viridis', alpha=0.7)
contour_lines_pos = ax2.contour(W_pos, T_pos, kde_values_pos, levels=filled_contours_pos.levels, colors='white', linewidths=0.5)
colorbar_pos = plt.colorbar(filled_contours_pos, ax=ax2)
colorbar_pos.add_lines(contour_lines_pos)
colorbar_pos.set_label('Probability density [1 / ((m/s) * deg)]')
ax2.set_xlabel('Wind Speed at 50m (m/s)')
ax2.set_ylabel('Wind Direction at 50m (deg)')
ax2.set_box_aspect(1)
ax2.legend(loc='upper left')
# Add text box for Positive Ri label
ax2.text(0.98, 0.02, 'Nonnegative Ri', transform=ax2.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

plt.show()
##########################################
# Do the same split Bi-KDE analysis but for the standard devination of time pairs of wind speed and direction
std_kde_columns = [
    'Avg Wind Speed (std dev) @ 50m [m/s]',
    'Avg Wind Direction (std dev) @ 50m [deg]',
    'Richardson Number (2-50m)',
]
std_kde_data = ds_m2_hourly[std_kde_columns]
std_finite_rows = np.isfinite(std_kde_data.to_numpy(dtype=float, na_value=np.nan)).all(axis=1)
print("Rows excluded from the standard-deviation Richardson KDE due to non-finite values:", (~std_finite_rows).sum())
std_kde_data = std_kde_data.loc[std_finite_rows]

std_richardson_number = std_kde_data['Richardson Number (2-50m)']
negative_Ri_mask = std_richardson_number < 0
# Preserve zero Richardson numbers in the nonnegative group.
positive_Ri_mask = std_richardson_number >= 0

# Extract paired wind speed and direction standard deviations for each Ri regime.
wind_speed_std_negative_Ri = std_kde_data.loc[negative_Ri_mask, std_kde_columns[0]]
wind_direction_std_negative_Ri = std_kde_data.loc[negative_Ri_mask, std_kde_columns[1]]

wind_speed_std_positive_Ri = std_kde_data.loc[positive_Ri_mask, std_kde_columns[0]]
wind_direction_std_positive_Ri = std_kde_data.loc[positive_Ri_mask, std_kde_columns[1]]

for label, samples in (('negative', wind_speed_std_negative_Ri), ('nonnegative', wind_speed_std_positive_Ri)):
    if len(samples) < 3:
        raise ValueError(f"Cannot calculate the {label} Richardson KDE: at least 3 finite observations are required.")

# Now you can create separate KDE plots for negative and positive Ri regimes
# Example for negative Ri regime
kde_negative_Ri = gaussian_kde(np.vstack([wind_speed_std_negative_Ri, wind_direction_std_negative_Ri]))
kde_positive_Ri = gaussian_kde(np.vstack([wind_speed_std_positive_Ri, wind_direction_std_positive_Ri]))
wind_speed_std_grid_pos = np.linspace(wind_speed_std_positive_Ri.min(), wind_speed_std_positive_Ri.max(), 100)
wind_direction_std_grid_pos = np.linspace(wind_direction_std_positive_Ri.min(), wind_direction_std_positive_Ri.max(), 100)
W_pos, T_pos = np.meshgrid(wind_speed_std_grid_pos, wind_direction_std_grid_pos)
positions_pos = np.vstack([W_pos.ravel(), T_pos.ravel()])
kde_values_pos = kde_positive_Ri(positions_pos).reshape(W_pos.shape)
wind_speed_std_grid_neg = np.linspace(wind_speed_std_negative_Ri.min(), wind_speed_std_negative_Ri.max(), 100)
wind_direction_std_grid_neg = np.linspace(wind_direction_std_negative_Ri.min(), wind_direction_std_negative_Ri.max(), 100)
W_neg, T_neg = np.meshgrid(wind_speed_std_grid_neg, wind_direction_std_grid_neg)
positions_neg = np.vstack([W_neg.ravel(), T_neg.ravel()])
kde_values_neg = kde_negative_Ri(positions_neg).reshape(W_neg.shape)

std_kde_time = minute_kde_time_series(ds_m2_filtered, std_kde_columns)

# Create a single figure with both subplots side-by-side
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 7), constrained_layout=True)
fig.suptitle('2D KDE of Hourly Mean Wind Speed and Direction std at 50m (Jan 1 - Nov 1 2026)')

# Negative Ri regime (left subplot)
plt.sca(ax1)
ax1.scatter(wind_speed_std_negative_Ri, wind_direction_std_negative_Ri, c='blue', label='Hourly data', alpha=0.3, s=3)
filled_contours_neg = ax1.contourf(W_neg, T_neg, kde_values_neg, levels=20, cmap='viridis', alpha=0.7)
contour_lines_neg = ax1.contour(W_neg, T_neg, kde_values_neg, levels=filled_contours_neg.levels, colors='white', linewidths=0.5)
colorbar_neg = plt.colorbar(filled_contours_neg, ax=ax1)
colorbar_neg.add_lines(contour_lines_neg)
colorbar_neg.set_label('Probability density [1 / ((m/s) * deg)]')
ax1.set_xlabel('Wind Speed std (m/s)')
ax1.set_ylabel('Wind Direction std (deg)')
ax1.set_box_aspect(1)
ax1.legend(loc='upper left')
# Add text box for Negative Ri label
ax1.text(0.98, 0.02, 'Negative Ri', transform=ax1.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

# Positive Ri regime (right subplot)
plt.sca(ax2)
ax2.scatter(wind_speed_std_positive_Ri, wind_direction_std_positive_Ri, c='red', label='Hourly data', alpha=0.3, s=3)
filled_contours_pos = ax2.contourf(W_pos, T_pos, kde_values_pos, levels=20, cmap='viridis', alpha=0.7)
contour_lines_pos = ax2.contour(W_pos, T_pos, kde_values_pos, levels=filled_contours_pos.levels, colors='white', linewidths=0.5)
colorbar_pos = plt.colorbar(filled_contours_pos, ax=ax2)
colorbar_pos.add_lines(contour_lines_pos)
colorbar_pos.set_label('Probability density [1 / ((m/s) * deg)]')
ax2.set_xlabel('Wind Speed std (m/s)')
ax2.set_ylabel('Wind Direction std (deg)')
ax2.set_box_aspect(1)
ax2.legend(loc='upper left')
# Add text box for Positive Ri label
ax2.text(0.98, 0.02, 'Nonnegative Ri', transform=ax2.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

plt.show()


##########################################
# To double check if the combine column values make sense, 
# we can make a time sereis plot of the wind speed, direction, and the combined wind change
# with the 1-hour data 
#in UTC 
import matplotlib.pyplot as plt

datetime_utc = ds_m2_filtered['datetime_utc'].to_numpy()
hourly_datetime_utc = ds_m2_hourly.index.to_numpy()
hourly_gap_indices = np.flatnonzero(np.diff(hourly_datetime_utc) > np.timedelta64(1, 'h')) + 1
hourly_plot_datetime = np.insert(hourly_datetime_utc, hourly_gap_indices, hourly_datetime_utc[hourly_gap_indices])

# Average the same valid minutes used to construct the complete hourly dataset.
hourly_valid_minutes = np.isfinite(ds_m2_filtered[hourly_columns].to_numpy(dtype=float, na_value=np.nan)).all(axis=1)
hourly_plot_data = pd.DataFrame({
    'datetime_utc': ds_m2_filtered['datetime_utc'],
    'wind_kde': wind_kde_time,
    'std_kde': std_kde_time,
    'vector_change': vector_comb_change,
    'abs_ws_chng': ds_m2_filtered['abs_ws_chng'],
    'abs_wd_chng': ds_m2_filtered['abs_wd_chng'],
}).loc[hourly_valid_minutes].set_index('datetime_utc').resample('1h').mean().reindex(ds_m2_hourly.index)
hourly_vector_threshold = hourly_plot_data['vector_change'].mean() + 2 * hourly_plot_data['vector_change'].std()

fig = plt.figure(figsize=(15, 16), constrained_layout=True)
grid = fig.add_gridspec(8, 2, height_ratios=[1] * 7 + [0.12])
ax1 = fig.add_subplot(grid[0, :])
ax2, ax3, ax4, ax5, ax6, ax7 = [
    fig.add_subplot(grid[row, :], sharex=ax1) for row in range(1, 7)
]
cax_wind = fig.add_subplot(grid[7, 0])
cax_std = fig.add_subplot(grid[7, 1])
for ax in (ax1, ax2, ax3, ax4, ax5, ax6):
    ax.tick_params(labelbottom=False)

ax1.plot(hourly_plot_datetime, np.insert(ds_m2_hourly['Avg Wind Speed @ 50m [m/s]'].to_numpy(dtype=float, na_value=np.nan), hourly_gap_indices, np.nan), color='blue')
ax1.set_ylabel('Speed\n(m/s)', fontsize=9)
ax1.set_title('Hourly mean wind conditions at 50 m (Jan-Nov 2026)', fontsize=11)
ax1.grid(True, alpha=0.3)

ax2.plot(hourly_plot_datetime, np.insert(ds_m2_hourly['Avg Wind Direction @ 50m [deg]'].to_numpy(dtype=float, na_value=np.nan), hourly_gap_indices, np.nan), color='red')
ax2.set_ylabel('Direction\n(deg)', fontsize=9)
ax2.grid(True, alpha=0.3)

ax3.plot(hourly_plot_datetime, np.insert(ds_m2_hourly['Avg Wind Speed (std dev) @ 50m [m/s]'].to_numpy(dtype=float, na_value=np.nan), hourly_gap_indices, np.nan), color='blue', label='Mean speed std dev')
ax3.set_ylabel('Speed std\n(m/s)', fontsize=9)
ax3.legend(fontsize=8)
ax3.grid(True, alpha=0.3)

ax4.plot(hourly_plot_datetime, np.insert(ds_m2_hourly['Avg Wind Direction (std dev) @ 50m [deg]'].to_numpy(dtype=float, na_value=np.nan), hourly_gap_indices, np.nan), color='red', label='Mean direction std dev')
ax4.set_ylabel('Direction std\n(deg)', fontsize=9)
ax4.legend(fontsize=8)
ax4.grid(True, alpha=0.3)

# Color each consecutive segment by its mean density.
def plot_kde_timeline(ax, values, ylabel, cax, colorbar_label, timestamps, scale_values, interval=np.timedelta64(1, 'm')):
    values = values.to_numpy(dtype=float, na_value=np.nan)
    dates = mdates.date2num(timestamps)
    points = np.column_stack((dates, values))
    consecutive = np.diff(timestamps) == interval
    valid_segments = np.isfinite(values[:-1]) & np.isfinite(values[1:]) & consecutive
    if not valid_segments.any():
        raise ValueError(f"No consecutive finite observations available for {ylabel}.")
    segments = np.stack((points[:-1], points[1:]), axis=1)[valid_segments]
    color_norm = mcolors.Normalize(vmin=scale_values.min(), vmax=scale_values.max())
    lines = LineCollection(segments, cmap='RdYlGn', norm=color_norm, linewidth=1)
    lines.set_array(((values[:-1] + values[1:]) / 2)[valid_segments])
    ax.add_collection(lines)
    ax.update_datalim(points[np.isfinite(values)])
    ax.autoscale_view()
    ax.set_ylabel(ylabel, fontsize=9)
    ax.figure.colorbar(lines, cax=cax, orientation='horizontal')
    cax.set_xlabel(colorbar_label, fontsize=9)
    cax.tick_params(labelsize=8)
    ax.grid(True, alpha=0.3)


plot_kde_timeline(ax5, hourly_plot_data['wind_kde'], 'Mean wind\nKDE', cax_wind, 'Mean minute wind KDE density [1 / ((m/s) * deg)]', hourly_datetime_utc, hourly_plot_data['wind_kde'], interval=np.timedelta64(1, 'h'))
plot_kde_timeline(ax6, hourly_plot_data['std_kde'], 'Mean std\nKDE', cax_std, 'Mean minute std KDE density [1 / ((m/s) * deg)]', hourly_datetime_utc, hourly_plot_data['std_kde'], interval=np.timedelta64(1, 'h'))

ax7.plot(hourly_plot_datetime, np.insert(hourly_plot_data['vector_change'].to_numpy(dtype=float, na_value=np.nan), hourly_gap_indices, np.nan), color='purple', linewidth=0.8, label='Mean minute vector step')
ax7.axhline(hourly_vector_threshold, color='black', linestyle='--', label=f'Hourly mean + 2 std: {hourly_vector_threshold:.2f} m/s')
ax7.set_xlabel('Datetime (UTC)')
ax7.set_ylabel('Mean vector\nstep (m/s)', fontsize=9)
ax7.legend(fontsize=8)
ax7.grid(True, alpha=0.3)

plt.show()
##############################################################################
# Plot the same variables from 00:00 through 23:00 UTC on May 7, 2026.
# with the 1-min data

may7_start = pd.Timestamp('2026-05-07 00:00:00')
may7_end = pd.Timestamp('2026-05-07 23:00:00')
may7_mask = (datetime_utc >= may7_start) & (datetime_utc <= may7_end)
may7_datetime = datetime_utc[may7_mask]
if may7_datetime.size == 0:
    raise ValueError("No observations are available from 00:00 to 23:00 UTC on May 7, 2026.")

may7_gap_indices = np.flatnonzero(np.diff(may7_datetime) > np.timedelta64(1, 'm')) + 1
may7_plot_datetime = np.insert(may7_datetime, may7_gap_indices, may7_datetime[may7_gap_indices])
may7_fig = plt.figure(figsize=(15, 16), constrained_layout=True)
may7_grid = may7_fig.add_gridspec(8, 2, height_ratios=[1] * 7 + [0.12])
may7_ax1 = may7_fig.add_subplot(may7_grid[0, :])
may7_ax2, may7_ax3, may7_ax4, may7_ax5, may7_ax6, may7_ax7 = [
    may7_fig.add_subplot(may7_grid[row, :], sharex=may7_ax1) for row in range(1, 7)
]
may7_cax_wind = may7_fig.add_subplot(may7_grid[7, 0])
may7_cax_std = may7_fig.add_subplot(may7_grid[7, 1])
for ax in (may7_ax1, may7_ax2, may7_ax3, may7_ax4, may7_ax5, may7_ax6):
    ax.tick_params(labelbottom=False)

may7_ax1.plot(may7_plot_datetime, np.insert(ds_m2_filtered['Avg Wind Speed @ 50m [m/s]'].to_numpy(dtype=float, na_value=np.nan)[may7_mask], may7_gap_indices, np.nan), color='blue')
may7_ax1.set_ylabel('Speed\n(m/s)', fontsize=9)
may7_ax1.set_title('1-min wind conditions at 50 m (May 7, 2026 UTC)', fontsize=11)
may7_ax1.grid(True, alpha=0.3)

may7_ax2.plot(may7_plot_datetime, np.insert(ds_m2_filtered['Avg Wind Direction @ 50m [deg]'].to_numpy(dtype=float, na_value=np.nan)[may7_mask], may7_gap_indices, np.nan), color='red')
may7_ax2.set_ylabel('Direction\n(deg)', fontsize=9)
may7_ax2.grid(True, alpha=0.3)

may7_ax3.plot(may7_plot_datetime, np.insert(wind_speed_std.to_numpy(dtype=float, na_value=np.nan)[may7_mask], may7_gap_indices, np.nan), color='blue', label='Speed std dev')
may7_ax3.set_ylabel('Speed std\n(m/s)', fontsize=9)
may7_ax3.legend(fontsize=8)
may7_ax3.grid(True, alpha=0.3)

may7_ax4.plot(may7_plot_datetime, np.insert(wind_direction_std.to_numpy(dtype=float, na_value=np.nan)[may7_mask], may7_gap_indices, np.nan), color='red', label='Direction std dev')
may7_ax4.set_ylabel('Direction std\n(deg)', fontsize=9)
may7_ax4.legend(fontsize=8)
may7_ax4.grid(True, alpha=0.3)

plot_kde_timeline(may7_ax5, wind_kde_time[may7_mask], 'Wind KDE', may7_cax_wind, 'Wind KDE density [1 / ((m/s) * deg)]', may7_datetime, wind_kde_time)
plot_kde_timeline(may7_ax6, std_kde_time[may7_mask], 'Std KDE', may7_cax_std, 'Std KDE density [1 / ((m/s) * deg)]', may7_datetime, std_kde_time)

may7_ax7.plot(may7_plot_datetime, np.insert(vector_comb_change.to_numpy(dtype=float, na_value=np.nan)[may7_mask], may7_gap_indices, np.nan), color='purple', linewidth=0.8, label='Vector step')
may7_ax7.axhline(vector_chang_thres, color='black', linestyle='--', label=f'Mean + 2 std: {vector_chang_thres:.2f} m/s')
may7_ax7.set_xlabel('Datetime (UTC)')
may7_ax7.set_ylabel('Vector step\n(m/s)', fontsize=9)
may7_ax7.legend(fontsize=8)
may7_ax7.grid(True, alpha=0.3)
may7_ax1.set_xlim(may7_start, may7_end)

plt.show()
##############################################################################
#Do the same spcific timeseries plot but for July 23-29, 2026 (UTC).

july23_start = pd.Timestamp('2026-07-23 00:00:00')
july23_end = pd.Timestamp('2026-07-29 23:00:00')
july23_mask = (datetime_utc >= july23_start) & (datetime_utc <= july23_end)
july23_datetime = datetime_utc[july23_mask]
if july23_datetime.size == 0:
    raise ValueError("No observations are available from 00:00 UTC on July 23 through 23:00 UTC on July 29, 2026.")

july23_gap_indices = np.flatnonzero(np.diff(july23_datetime) > np.timedelta64(1, 'm')) + 1
july23_plot_datetime = np.insert(july23_datetime, july23_gap_indices, july23_datetime[july23_gap_indices])
july23_fig = plt.figure(figsize=(15, 16), constrained_layout=True)
july23_grid = july23_fig.add_gridspec(8, 2, height_ratios=[1] * 7 + [0.12])
july23_ax1 = july23_fig.add_subplot(july23_grid[0, :])
july23_ax2, july23_ax3, july23_ax4, july23_ax5, july23_ax6, july23_ax7 = [
    july23_fig.add_subplot(july23_grid[row, :], sharex=july23_ax1) for row in range(1, 7)
]
july23_cax_wind = july23_fig.add_subplot(july23_grid[7, 0])
july23_cax_std = july23_fig.add_subplot(july23_grid[7, 1])
for ax in (july23_ax1, july23_ax2, july23_ax3, july23_ax4, july23_ax5, july23_ax6):
    ax.tick_params(labelbottom=False)

july23_ax1.plot(july23_plot_datetime, np.insert(ds_m2_filtered['Avg Wind Speed @ 50m [m/s]'].to_numpy(dtype=float, na_value=np.nan)[july23_mask], july23_gap_indices, np.nan), color='blue')
july23_ax1.set_ylabel('Speed\n(m/s)', fontsize=9)
july23_ax1.set_title('1-min wind conditions at 50 m (July 23–29, 2026 UTC)', fontsize=11)
july23_ax1.grid(True, alpha=0.3)

july23_ax2.plot(july23_plot_datetime, np.insert(ds_m2_filtered['Avg Wind Direction @ 50m [deg]'].to_numpy(dtype=float, na_value=np.nan)[july23_mask], july23_gap_indices, np.nan), color='red')
july23_ax2.set_ylabel('Direction\n(deg)', fontsize=9)
july23_ax2.grid(True, alpha=0.3)

july23_ax3.plot(july23_plot_datetime, np.insert(wind_speed_std.to_numpy(dtype=float, na_value=np.nan)[july23_mask], july23_gap_indices, np.nan), color='blue', label='Speed std dev')
july23_ax3.set_ylabel('Speed std\n(m/s)', fontsize=9)
july23_ax3.legend(fontsize=8)
july23_ax3.grid(True, alpha=0.3)

july23_ax4.plot(july23_plot_datetime, np.insert(wind_direction_std.to_numpy(dtype=float, na_value=np.nan)[july23_mask], july23_gap_indices, np.nan), color='red', label='Direction std dev')
july23_ax4.set_ylabel('Direction std\n(deg)', fontsize=9)
july23_ax4.legend(fontsize=8)
july23_ax4.grid(True, alpha=0.3)

plot_kde_timeline(july23_ax5, wind_kde_time[july23_mask], 'Wind KDE', july23_cax_wind, 'Wind KDE density [1 / ((m/s) * deg)]', july23_datetime, wind_kde_time)
plot_kde_timeline(july23_ax6, std_kde_time[july23_mask], 'Std KDE', july23_cax_std, 'Std KDE density [1 / ((m/s) * deg)]', july23_datetime, std_kde_time)

july23_ax7.plot(july23_plot_datetime, np.insert(vector_comb_change.to_numpy(dtype=float, na_value=np.nan)[july23_mask], july23_gap_indices, np.nan), color='purple', linewidth=0.8, label='Vector step')
july23_ax7.axhline(vector_chang_thres, color='black', linestyle='--', label=f'Mean + 2 std: {vector_chang_thres:.2f} m/s')
july23_ax7.set_xlabel('Datetime (UTC)')
july23_ax7.set_ylabel('Vector step\n(m/s)', fontsize=9)
july23_ax7.legend(fontsize=8)
july23_ax7.grid(True, alpha=0.3)
july23_ax1.set_xlim(july23_start, july23_end)

plt.show()

##############################################################################
# Export complete hourly observations, using the same averages as the overall plot.
# Change columns are means of the existing minute-to-minute changes.
hourly_vector_change = hourly_plot_data['vector_change']
hourly_vector_event = hourly_vector_change.gt(hourly_vector_threshold).where(
    hourly_vector_change.notna() & np.isfinite(hourly_vector_threshold)
).astype('boolean')
output_df = pd.DataFrame({
    'datetime_utc': ds_m2_hourly.index,
    'wind_speed': ds_m2_hourly['Avg Wind Speed @ 50m [m/s]'],
    'abs_ws_chng': hourly_plot_data['abs_ws_chng'],
    'wind_direction': ds_m2_hourly['Avg Wind Direction @ 50m [deg]'],
    'abs_wd_chng': hourly_plot_data['abs_wd_chng'],
    'wind_speed_std': ds_m2_hourly['Avg Wind Speed (std dev) @ 50m [m/s]'],
    'wind_direction_std': ds_m2_hourly['Avg Wind Direction (std dev) @ 50m [deg]'],
    'vector_comb_change': hourly_vector_change,
    'vector_shift_event': hourly_vector_event,
    'wind_kde_density': hourly_plot_data['wind_kde'],
    'std_kde_density': hourly_plot_data['std_kde']
}, index=ds_m2_hourly.index)

csv_name = '2026_JanNov_1hour_wind_variability.csv'
csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), csv_name)
output_df.to_csv(csv_path, index=False)

print(f'Wind variability data saved to {csv_path}')