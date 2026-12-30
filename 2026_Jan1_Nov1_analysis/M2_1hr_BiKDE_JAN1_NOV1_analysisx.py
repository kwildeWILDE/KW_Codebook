# import necessary libraries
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

###############################################################
# Pulling the M2 1-Hour M2 Data 
# Jan 1 to Nov 1 2026 
#Data is at 50m height 

dp_m2 ="C:/Users/kwilde/OneDrive - NLR/Documents"
file_path_m2 = f"{dp_m2}/M2_1hr_Jan1_Nov1_Datapull.xlsx"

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
mst_time = pd.to_datetime(ds_m2['DATE (MM/DD/YYYY)']).astype(str) + ' ' + ds_m2['HOUR-MST'].astype(str) + ':00'

ds_m2['datetime'] = pd.to_datetime(mst_time)
ds_m2['datetime_utc'] = ds_m2['datetime'] + pd.Timedelta(hours=7)

#read to see if the time conversion worked correctly
# print(ds_m2[['datetime', 'datetime_utc']].head())
# Awesome 'datetime_utc" works perfectly #

#Getting thedata quality mesh for the M2 dataset
status_code = ds_m2['Avg EFM Status Code']
#make a mask for good quality code
#that skips the poor quality data (EFM Status Code > 10 )
good_quality_mask = status_code <= 10
ds_m2 = ds_m2.loc[good_quality_mask]

#read to see if the quality filtering worked correctly
# print(ds_m2[['Avg EFM Status Code']].head())
# Quality mesh works !!

# Another filter through the dataset is for it to skip over unrealisitic values like '-99999'
ds_m2 = ds_m2.replace(-99999, np.nan)

# Remove complete runs of three or more hourly readings that are flat in any variable.
# NOTE: THE SPECIFIC HUMIDITY IS AT 2m height, while other variables are at 50m
flat_threshold = 3  # consecutive hourly readings
flat_tolerance = 1e-6
flat_columns = [
    'Avg Temperature @ 50m [deg C]',
    'Avg Specific Humidity [g/Kg]',
    'Avg Avg Wind Speed @ 50m [m/s]',
    'Avg Turbulence Intensity @ 50m',
    'Avg Richardson Number (2-50m)',
]
before_flat_filter = len(ds_m2)
ordered_m2 = ds_m2.sort_values('datetime_utc')
consecutive_hour = ordered_m2['datetime_utc'].diff().eq(pd.Timedelta(hours=1))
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
ds_m2_filtered = ds_m2.copy()
print("Filtered dataset created." , ds_m2_filtered.head())
print("Number of data points in filtered dataset:", len(ds_m2_filtered))

#############################################################################
## Now that we have the data pulled and filtered, let's try to apply a KDE equation 
# to wind speed and temperature at height 50m 

# KDE requires a finite wind speed and temperature for each observation.
kde_columns = ['Avg Avg Wind Speed @ 50m [m/s]', 'Avg Temperature @ 50m [deg C]']
valid_kde_rows = np.isfinite(ds_m2_filtered[kde_columns].to_numpy()).all(axis=1)
print("Number of rows excluded from KDE due to missing or non-finite values:", (~valid_kde_rows).sum())
ds_m2_filtered = ds_m2_filtered.loc[valid_kde_rows].copy()

# Extract wind speed and temperature for all data points (d x 2 matrix: N = [wind_speed, temperature])
wind_speed_data = ds_m2_filtered['Avg Avg Wind Speed @ 50m [m/s]'].values
temperature_data = ds_m2_filtered['Avg Temperature @ 50m [deg C]'].values
N_matrix = np.column_stack((wind_speed_data, temperature_data))  # (n x 2) matrix where each row is [wind_speed_i, temperature_i]

n = len(ds_m2_filtered)  # Total number of data points for KDE calculation
if n < 3:
    raise ValueError("At least three finite wind speed and temperature pairs are required for a 2D KDE.")

# Calculate the empirical covariance matrix (2 x 2) for the bi-variate data
# Σ = 2x2 empirical sample covariance matrix computed from sample deviations
empirical_covariance = np.cov(N_matrix.T)  # (2 x 2) matrix

# Calculate the bandwidth matrix H using Silverman's Rule for 2D data:
# H = (4/(n(m+2)))^(2/(m+4)) * Σ  where m=2 (dimensions)
# H = (4/(n*4))^(2/6) * Σ = (1/n)^(1/3) * Σ
m = 2  # dimensions (wind speed and temperature)
H = ((4 / (n * (m + 2)))**((2 / (m + 4)))) * empirical_covariance

# H is the kernel covariance, not a standard-deviation matrix. The Gaussian
# exponent is diff.T @ H_inv @ diff, and sqrt(det(H)) normalizes the density.
try:
    np.linalg.cholesky(H)
except np.linalg.LinAlgError as exc:
    raise ValueError("The KDE bandwidth covariance must be positive definite; check the input data.") from exc
H_inv = np.linalg.inv(H)
normalization = 1 / (n * 2 * np.pi * np.sqrt(np.linalg.det(H)))
bi_kde_values = []

for n_idx in range(n):
    diff = N_matrix[n_idx] - N_matrix
    squared_distance = np.einsum('ij,jk,ik->i', diff, H_inv, diff)
    bi_kde_values.append(normalization * np.exp(-0.5 * squared_distance).sum())

bi_kde_values = np.asarray(bi_kde_values)

# SciPy supports the same full covariance matrix and Silverman bandwidth as H.
kde = gaussian_kde(N_matrix.T, bw_method='silverman')
scipy_kde_values = kde(N_matrix.T)
absolute_difference = np.abs(bi_kde_values - scipy_kde_values)
print("Maximum absolute difference between manual and SciPy KDE:", absolute_difference.max())
print("Manual and SciPy KDE agree:", np.allclose(bi_kde_values, scipy_kde_values, rtol=1e-10, atol=1e-12))
print("Silverman bandwidth factor (dimensionless):", kde.factor)
print("Shared bandwidth covariance matrix H (wind speed, temperature):\n", H)

# Test the bi-variable KDE calculation for the first few data points
print("Bi-variable KDE results (first 5 data points of wind speed and temperature at 50m):")
for idx in range(min(5, len(bi_kde_values), len(N_matrix))):
    wind_speed_value, temperature_value = N_matrix[idx]
    print(
        f"  Point {idx}: Wind speed = {wind_speed_value:.6f} m/s, "
        f"Temperature = {temperature_value:.6f} °C, "
        f"Manual KDE = {bi_kde_values[idx]:.6e}, SciPy KDE = {scipy_kde_values[idx]:.6e}"
    )

# Animate individual normalized Gaussian kernels, not the sum over all points.
# Their covariance H is shared, so only their centers change between frames.
animation_points = N_matrix[:25]
padding = 4 * np.sqrt(np.diag(H))
x_limits = (animation_points[:, 0].min() - padding[0], animation_points[:, 0].max() + padding[0])
y_limits = (animation_points[:, 1].min() - padding[1], animation_points[:, 1].max() + padding[1])
kernel_x, kernel_y = np.meshgrid(
    np.linspace(*x_limits, 150), np.linspace(*y_limits, 150)
)
kernel_positions = np.dstack((kernel_x, kernel_y))
kernel_peak = 1 / (2 * np.pi * np.sqrt(np.linalg.det(H)))
kernel_levels = np.linspace(0, kernel_peak, 12)
fig, ax = plt.subplots(figsize=(8, 6))
color_scale = plt.cm.ScalarMappable(norm=mcolors.Normalize(0, kernel_peak), cmap='viridis')
fig.colorbar(color_scale, ax=ax, label='Individual kernel PDF [1 / ((m/s) * °C)]')

def update(frame):
    single_point = animation_points[frame]
    kernel_pdf = multivariate_normal.pdf(kernel_positions, mean=single_point, cov=H)
    ax.clear()
    ax.contourf(kernel_x, kernel_y, kernel_pdf, levels=kernel_levels, cmap='viridis', alpha=0.8)
    ax.scatter(N_matrix[:, 0], N_matrix[:, 1], c='blue', alpha=0.15, s=3, label='Data points')
    ax.scatter(single_point[0], single_point[1], c='red', s=50, label='Kernel center')
    ax.set_xlim(x_limits)
    ax.set_ylim(y_limits)
    ax.set_xlabel('Wind Speed at 50m (m/s)')
    ax.set_ylabel('Temperature at 50m (°C)')
    ax.set_title(
        f'Individual Gaussian kernel: point {frame + 1} of {len(animation_points)}\n'
        f'Wind speed = {single_point[0]:.3f} m/s, Temperature = {single_point[1]:.3f} °C'
    )
    ax.legend()

ani = animation.FuncAnimation(fig, update, frames=len(animation_points), interval=500, repeat=False)
save_path = 'C:/Users/kwilde/Documents/GitHub/KW_Codebook/2026_Jan1_Nov1_analysis/kernel_orientation.gif'
ani.save(save_path, writer='pillow', fps=2)
print(f"Saved kernel_orientation.gif at {save_path}")
plt.show()

#save the individual kernel gif as an animated gif 



# Create a 2D KDE plot for wind speed and temperature at 50m height
wind_speed = ds_m2_filtered['Avg Avg Wind Speed @ 50m [m/s]']
temperature = ds_m2_filtered['Avg Temperature @ 50m [deg C]']

# Create a grid for evaluation
wind_speed_grid = np.linspace(wind_speed.min(), wind_speed.max(), 100)
temperature_grid = np.linspace(temperature.min(), temperature.max(), 100)
W, T = np.meshgrid(wind_speed_grid, temperature_grid)
positions = np.vstack([W.ravel(), T.ravel()])
kde_values = kde(positions).reshape(W.shape)

# Plot the KDE as a contour plot
plt.figure(figsize=(8, 6))
plt.scatter(wind_speed, temperature, c='blue', label='Raw Data', alpha=0.3, s=3)
filled_contours = plt.contourf(W, T, kde_values, levels=20, cmap='viridis', alpha=0.7)
contour_lines = plt.contour(W, T, kde_values, levels=filled_contours.levels, colors='white', linewidths=0.5)
colorbar = plt.colorbar(filled_contours)
colorbar.add_lines(contour_lines)
colorbar.set_label('Probability density [1 / ((m/s) * °C)]')

plt.xlabel('Wind Speed at 50m (m/s)')
plt.ylabel('Temperature at 50m (°C)')
plt.title('2D KDE of Wind Speed and Temperature at 50m Height (Jan 1 - Nov 1 2026)')
plt.legend()
plt.show()
import matplotlib.pyplot as plt

# Extract wind speed and temperature for plotting
wind_speed = N_matrix[:, 0]
temperature = N_matrix[:, 1]

########################################################
# Do the same analysis but spit the data into regimes of negative and positive Richardson Number 
# 'Avg Richardson Number (2-50m)'
richardson_number = ds_m2_filtered['Avg Richardson Number (2-50m)']

negative_Ri_mask = richardson_number < 0
positive_Ri_mask = richardson_number >= 0

# Extract wind speed and temperature for negative and positive Ri regimes
wind_speed_negative_Ri = wind_speed[negative_Ri_mask]
temperature_negative_Ri = temperature[negative_Ri_mask]

wind_speed_positive_Ri = wind_speed[positive_Ri_mask]
temperature_positive_Ri = temperature[positive_Ri_mask]

# Now you can create separate KDE plots for negative and positive Ri regimes
# Example for negative Ri regime
kde_negative_Ri = gaussian_kde(np.vstack([wind_speed_negative_Ri, temperature_negative_Ri]))
wind_speed_grid_neg = np.linspace(wind_speed_negative_Ri.min(), wind_speed_negative_Ri.max(), 100)
temperature_grid_neg = np.linspace(temperature_negative_Ri.min(), temperature_negative_Ri.max(), 100)
W_neg, T_neg = np.meshgrid(wind_speed_grid_neg, temperature_grid_neg)
positions_neg = np.vstack([W_neg.ravel(), T_neg.ravel()])
kde_values_neg = kde_negative_Ri(positions_neg).reshape(W_neg.shape)


# Create a single figure with both subplots side-by-side
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 7), constrained_layout=True)
fig.suptitle('2D KDE of Wind Speed and Temperature at 50m Height (Jan 1 - Nov 1 2026) Positive and Negative Ri')

# Negative Ri regime (left subplot)
kde_positive_Ri = gaussian_kde(np.vstack([wind_speed_positive_Ri, temperature_positive_Ri]))
wind_speed_grid_pos = np.linspace(wind_speed_positive_Ri.min(), wind_speed_positive_Ri.max(), 100)
temperature_grid_pos = np.linspace(temperature_positive_Ri.min(), temperature_positive_Ri.max(), 100)
W_pos, T_pos = np.meshgrid(wind_speed_grid_pos, temperature_grid_pos)
positions_pos = np.vstack([W_pos.ravel(), T_pos.ravel()])
kde_values_pos = kde_positive_Ri(positions_pos).reshape(W_pos.shape)

plt.sca(ax1)
ax1.scatter(wind_speed_negative_Ri, temperature_negative_Ri, c='blue', label='Raw Data', alpha=0.3, s=3)
filled_contours_neg = ax1.contourf(W_neg, T_neg, kde_values_neg, levels=20, cmap='viridis', alpha=0.7)
contour_lines_neg = ax1.contour(W_neg, T_neg, kde_values_neg, levels=filled_contours_neg.levels, colors='white', linewidths=0.5)
colorbar_neg = plt.colorbar(filled_contours_neg, ax=ax1)
colorbar_neg.add_lines(contour_lines_neg)
colorbar_neg.set_label('Probability density [1 / ((m/s) * °C)]')
ax1.set_xlabel('Wind Speed at 50m (m/s)')
ax1.set_ylabel('Temperature at 50m (°C)')
ax1.set_box_aspect(1)
ax1.legend(loc='upper left')
# Add text box for Negative Ri label
ax1.text(0.98, 0.02, 'Negative Ri', transform=ax1.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

# Positive Ri regime (right subplot)
plt.sca(ax2)
ax2.scatter(wind_speed_positive_Ri, temperature_positive_Ri, c='red', label='Raw Data', alpha=0.3, s=3)
filled_contours_pos = ax2.contourf(W_pos, T_pos, kde_values_pos, levels=20, cmap='viridis', alpha=0.7)
contour_lines_pos = ax2.contour(W_pos, T_pos, kde_values_pos, levels=filled_contours_pos.levels, colors='white', linewidths=0.5)
colorbar_pos = plt.colorbar(filled_contours_pos, ax=ax2)
colorbar_pos.add_lines(contour_lines_pos)
colorbar_pos.set_label('Probability density [1 / ((m/s) * °C)]')
ax2.set_xlabel('Wind Speed at 50m (m/s)')
ax2.set_ylabel('Temperature at 50m (°C)')
ax2.set_box_aspect(1)
ax2.legend(loc='upper left')
# Add text box for Positive Ri label
ax2.text(0.98, 0.02, 'Positive Ri', transform=ax2.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

plt.show()

#######################################################################################
#Do the same split positive and negative Ri KDE analysis but for temperature (at 50 m) and specific humidity at 2m
temperature_50m = ds_m2_filtered['Avg Temperature @ 50m [deg C]']
specific_humidity_2m = ds_m2_filtered['Avg Specific Humidity [g/Kg]']

# Split into positive and negative Ri regimes
temperature_negative_Ri = temperature_50m[negative_Ri_mask]
temperature_positive_Ri = temperature_50m[positive_Ri_mask]
specific_humidity_negative_Ri = specific_humidity_2m[negative_Ri_mask]
specific_humidity_positive_Ri = specific_humidity_2m[positive_Ri_mask]

# Now you can create separate KDE plots for negative and positive Ri regimes
# Example for negative Ri regime
kde_negative_Ri = gaussian_kde(np.vstack([temperature_negative_Ri, specific_humidity_negative_Ri]))
temperature_grid_neg = np.linspace(temperature_negative_Ri.min(), temperature_negative_Ri.max(), 100)
specific_humidity_grid_neg = np.linspace(specific_humidity_negative_Ri.min(), specific_humidity_negative_Ri.max(), 100)
T_neg, SH_neg = np.meshgrid(temperature_grid_neg, specific_humidity_grid_neg)
positions_neg = np.vstack([T_neg.ravel(), SH_neg.ravel()])
kde_values_neg = kde_negative_Ri(positions_neg).reshape(T_neg.shape)

# Example for positive Ri regime
kde_positive_Ri = gaussian_kde(np.vstack([temperature_positive_Ri, specific_humidity_positive_Ri]))
temperature_grid_pos = np.linspace(temperature_positive_Ri.min(), temperature_positive_Ri.max(), 100)
specific_humidity_grid_pos = np.linspace(specific_humidity_positive_Ri.min(), specific_humidity_positive_Ri.max(), 100)
T_pos, SH_pos = np.meshgrid(temperature_grid_pos, specific_humidity_grid_pos)
positions_pos = np.vstack([T_pos.ravel(), SH_pos.ravel()])
kde_values_pos = kde_positive_Ri(positions_pos).reshape(T_pos.shape)

# Create a single figure with both subplots side-by-side for temperature and specific humidity
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 7), constrained_layout=True)
fig.suptitle('2D KDE of Temperature at 50m and Specific Humidity at 2m (Jan 1 - Nov 1 2026) Positive and Negative Ri')

# Negative Ri regime
ax1.scatter(temperature_negative_Ri, specific_humidity_negative_Ri, c='blue', label='Raw Data', alpha=0.3, s=3)
filled_contours_neg = ax1.contourf(T_neg, SH_neg, kde_values_neg, levels=20, cmap='viridis', alpha=0.7)
contour_lin_neg = ax1.contour(T_neg, SH_neg, kde_values_neg, levels=filled_contours_neg.levels, colors='white', linewidths=0.5)
# ax1.set_title('Negative Ri')
ax1.set_xlabel('Temperature @ 50m [°C]')
ax1.set_ylabel('Specific Humidity @ 2m [g/Kg]')
fig.colorbar(filled_contours_neg, ax=ax1)
# Add text box for Negative Ri label
ax1.text(0.98, 0.02, 'Negative Ri', transform=ax1.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

# Positive Ri regime
ax2.scatter(temperature_positive_Ri, specific_humidity_positive_Ri, c='red', label='Raw Data', alpha=0.3, s=3)
filled_contours_pos = ax2.contourf(T_pos, SH_pos, kde_values_pos, levels=20, cmap='viridis', alpha=0.7)
contour_lin_pos = ax2.contour(T_pos, SH_pos, kde_values_pos, levels=filled_contours_pos.levels, colors='white', linewidths=0.5)
# ax2.set_title('Positive Ri')
ax2.set_xlabel('Temperature @ 50m [°C]')
ax2.set_ylabel('Specific Humidity @ 2m [g/Kg]')
fig.colorbar(filled_contours_pos, ax=ax2)
# Add text box for Positive Ri label
ax2.text(0.98, 0.02, 'Positive Ri', transform=ax2.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

plt.show()

######################################################################################
#Do the same split positive and negative Ri KDE analysis for wind speed @ 50m and specific humidity at 2m

wind_speed_50m = ds_m2_filtered['Avg Avg Wind Speed @ 50m [m/s]']
specific_humidity_2m = ds_m2_filtered['Avg Specific Humidity [g/Kg]']

# Split into positive and negative Ri regimes
wind_speed_negative_Ri = wind_speed_50m[negative_Ri_mask]
wind_speed_positive_Ri = wind_speed_50m[positive_Ri_mask]
specific_humidity_negative_Ri = specific_humidity_2m[negative_Ri_mask]
specific_humidity_positive_Ri = specific_humidity_2m[positive_Ri_mask]  

#Now you can create separate KDE plots for negative and positive Ri regimes
#Example for negative Ri regime
kde_negative_Ri = gaussian_kde(np.vstack([wind_speed_negative_Ri, specific_humidity_negative_Ri]))
wind_speed_grid_neg = np.linspace(wind_speed_negative_Ri.min(), wind_speed_negative_Ri.max(), 100)
specific_humidity_grid_neg = np.linspace(specific_humidity_negative_Ri.min(), specific_humidity_negative_Ri.max(), 100)
W_neg, SH_neg = np.meshgrid(wind_speed_grid_neg, specific_humidity_grid_neg)
positions_neg = np.vstack([W_neg.ravel(), SH_neg.ravel()])
kde_values_neg = kde_negative_Ri(positions_neg).reshape(W_neg.shape)

# Example for positive Ri regime
kde_positive_Ri = gaussian_kde(np.vstack([wind_speed_positive_Ri, specific_humidity_positive_Ri]))
wind_speed_grid_pos = np.linspace(wind_speed_positive_Ri.min(), wind_speed_positive_Ri.max(), 100)
specific_humidity_grid_pos = np.linspace(specific_humidity_positive_Ri.min(), specific_humidity_positive_Ri.max(), 100)
W_pos, SH_pos = np.meshgrid(wind_speed_grid_pos, specific_humidity_grid_pos)
positions_pos = np.vstack([W_pos.ravel(), SH_pos.ravel()])
kde_values_pos = kde_positive_Ri(positions_pos).reshape(W_pos.shape)

#create a single figure with the subplots side-by-side for negative and positive Ri regimes
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 7), constrained_layout=True)
fig.suptitle('2D KDE of Wind Speed and Specific Humidity at 2m Height (Jan 1 - Nov 1 2026) Positive and Negative Ri')

# Negative Ri regime (left subplot)
kde_negative_Ri = gaussian_kde(np.vstack([wind_speed_negative_Ri, specific_humidity_negative_Ri]))
wind_speed_grid_neg = np.linspace(wind_speed_negative_Ri.min(), wind_speed_negative_Ri.max(), 100)
specific_humidity_grid_neg = np.linspace(specific_humidity_negative_Ri.min(), specific_humidity_negative_Ri.max(), 100)
W_neg, SH_neg = np.meshgrid(wind_speed_grid_neg, specific_humidity_grid_neg)
positions_neg = np.vstack([W_neg.ravel(), SH_neg.ravel()])
kde_values_neg = kde_negative_Ri(positions_neg).reshape(W_neg.shape)

kde_positive_Ri = gaussian_kde(np.vstack([wind_speed_positive_Ri, specific_humidity_positive_Ri]))
wind_speed_grid_pos = np.linspace(wind_speed_positive_Ri.min(), wind_speed_positive_Ri.max(), 100)
specific_humidity_grid_pos = np.linspace(specific_humidity_positive_Ri.min(), specific_humidity_positive_Ri.max(), 100)
W_pos, SH_pos = np.meshgrid(wind_speed_grid_pos, specific_humidity_grid_pos)
positions_pos = np.vstack([W_pos.ravel(), SH_pos.ravel()])
kde_values_pos = kde_positive_Ri(positions_pos).reshape(W_pos.shape)

plt.sca(ax1)
ax1.scatter(wind_speed_negative_Ri, specific_humidity_negative_Ri, c='blue', label='Raw Data', alpha=0.3, s=3)
filled_contours_neg = ax1.contourf(W_neg, SH_neg, kde_values_neg, levels=20, cmap='viridis', alpha=0.7)
contour_lines_neg = ax1.contour(W_neg, SH_neg, kde_values_neg, levels=filled_contours_neg.levels, colors='white', linewidths=0.5)
colorbar_neg = plt.colorbar(filled_contours_neg, ax=ax1)
colorbar_neg.add_lines(contour_lines_neg)
colorbar_neg.set_label('Probability density [1 / ((m/s) * (g/kg))]')
ax1.set_xlabel('Wind Speed at 50m (m/s)')
ax1.set_ylabel('Specific Humidity at 2m (kg/kg)')
ax1.set_box_aspect(1)
ax1.legend(loc='upper left')
# Add text box for Negative Ri label
ax1.text(0.98, 0.02, 'Negative Ri', transform=ax1.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

# Positive Ri regime (right subplot)
plt.sca(ax2)
ax2.scatter(wind_speed_positive_Ri, specific_humidity_positive_Ri, c='red', label='Raw Data', alpha=0.3, s=3)
filled_contours_pos = ax2.contourf(W_pos, SH_pos, kde_values_pos, levels=20, cmap='viridis', alpha=0.7)
contour_lines_pos = ax2.contour(W_pos, SH_pos, kde_values_pos, levels=filled_contours_pos.levels, colors='white', linewidths=0.5)
colorbar_pos = plt.colorbar(filled_contours_pos, ax=ax2)
colorbar_pos.add_lines(contour_lines_pos)
colorbar_pos.set_label('Probability density [1 / ((m/s) * (g/kg))]')
ax2.set_xlabel('Wind Speed at 50m (m/s)')
ax2.set_ylabel('Specific Humidity at 2m (g/kg)')
ax2.set_box_aspect(1)
ax2.legend(loc='upper left')
# Add text box for Positive Ri label
ax2.text(0.98, 0.02, 'Positive Ri', transform=ax2.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

plt.show()

#######################################################################################
# Do the same split postive and negative Ri KDE anlysis but for wind speed and turbulence intensity at 50m
# 'Avg Turbulence Intensity @ 50m'

turbulence_intensity_50m = ds_m2_filtered['Avg Turbulence Intensity @ 50m']

# Split into positive and negative Ri regimes
turbulence_intensity_negative_Ri = turbulence_intensity_50m[negative_Ri_mask]
turbulence_intensity_positive_Ri = turbulence_intensity_50m[positive_Ri_mask]
wind_speed_negative_Ri = wind_speed[negative_Ri_mask]
wind_speed_positive_Ri = wind_speed[positive_Ri_mask]

# Now you can create separate KDE plots for negative and positive Ri regimes
# Example for negative Ri regime
kde_negative_Ri = gaussian_kde(np.vstack([wind_speed_negative_Ri, turbulence_intensity_negative_Ri]))
wind_speed_grid_neg = np.linspace(wind_speed_negative_Ri.min(), wind_speed_negative_Ri.max(), 100)
turbulence_intensity_grid_neg = np.linspace(turbulence_intensity_negative_Ri.min(), turbulence_intensity_negative_Ri.max(), 100)
W_neg, TI_neg = np.meshgrid(wind_speed_grid_neg, turbulence_intensity_grid_neg)
positions_neg = np.vstack([W_neg.ravel(), TI_neg.ravel()])
kde_values_neg = kde_negative_Ri(positions_neg).reshape(W_neg.shape)

# Create a single figure with both subplots side-by-side
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 7), constrained_layout=True)
fig.suptitle('2D KDE of Wind Speed and Turbulence Intensity at 50m Height (Jan 1 - Nov 1 2026) Positive and Negative Ri')

# Negative Ri regime (left subplot)
kde_negative_Ri = gaussian_kde(np.vstack([wind_speed_negative_Ri, turbulence_intensity_negative_Ri]))
wind_speed_grid_neg = np.linspace(wind_speed_negative_Ri.min(), wind_speed_negative_Ri.max(), 100)
turbulence_intensity_grid_neg = np.linspace(turbulence_intensity_negative_Ri.min(), turbulence_intensity_negative_Ri.max(), 100)
W_neg, TI_neg = np.meshgrid(wind_speed_grid_neg, turbulence_intensity_grid_neg)
positions_neg = np.vstack([W_neg.ravel(), TI_neg.ravel()])
kde_values_neg = kde_negative_Ri(positions_neg).reshape(W_neg.shape)

kde_positive_Ri = gaussian_kde(np.vstack([wind_speed_positive_Ri, turbulence_intensity_positive_Ri]))
wind_speed_grid_pos = np.linspace(wind_speed_positive_Ri.min(), wind_speed_positive_Ri.max(), 100)
turbulence_intensity_grid_pos = np.linspace(turbulence_intensity_positive_Ri.min(), turbulence_intensity_positive_Ri.max(), 100)
W_pos, TI_pos = np.meshgrid(wind_speed_grid_pos, turbulence_intensity_grid_pos)
positions_pos = np.vstack([W_pos.ravel(), TI_pos.ravel()])
kde_values_pos = kde_positive_Ri(positions_pos).reshape(W_pos.shape)

plt.sca(ax1)
ax1.scatter(wind_speed_negative_Ri, turbulence_intensity_negative_Ri, c='blue', label='Raw Data', alpha=0.3, s=3)
filled_contours_neg = ax1.contourf(W_neg, TI_neg, kde_values_neg, levels=20, cmap='viridis', alpha=0.7)
contour_lines_neg = ax1.contour(W_neg, TI_neg, kde_values_neg, levels=filled_contours_neg.levels, colors='white', linewidths=0.5)
colorbar_neg = plt.colorbar(filled_contours_neg, ax=ax1)
colorbar_neg.add_lines(contour_lines_neg)
colorbar_neg.set_label('Probability density [1 / ((m/s) * (m/s))]')
ax1.set_xlabel('Wind Speed at 50m (m/s)')
ax1.set_ylabel('Turbulence Intensity at 50m (m/s)')
ax1.set_box_aspect(1)
ax1.legend(loc='upper left')
# Add text box for Negative Ri label
ax1.text(0.98, 0.02, 'Negative Ri', transform=ax1.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

# Positive Ri regime (right subplot)
plt.sca(ax2)
ax2.scatter(wind_speed_positive_Ri, turbulence_intensity_positive_Ri, c='red', label='Raw Data', alpha=0.3, s=3)
filled_contours_pos = ax2.contourf(W_pos, TI_pos, kde_values_pos, levels=20, cmap='viridis', alpha=0.7)
contour_lines_pos = ax2.contour(W_pos, TI_pos, kde_values_pos, levels=filled_contours_pos.levels, colors='white', linewidths=0.5)
colorbar_pos = plt.colorbar(filled_contours_pos, ax=ax2)
colorbar_pos.add_lines(contour_lines_pos)
colorbar_pos.set_label('Probability density [1 / ((m/s) * (m/s))]')
ax2.set_xlabel('Wind Speed at 50m (m/s)')
ax2.set_ylabel('Turbulence Intensity at 50m (m/s)')
ax2.set_box_aspect(1)
ax2.legend(loc='upper left')
# Add text box for Positive Ri label
ax2.text(0.98, 0.02, 'Positive Ri', transform=ax2.transAxes, fontsize=11, verticalalignment='bottom', 
         horizontalalignment='right', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

plt.show()

###############################################################################################################################
# on the same plot make subplots of the timeseries for wind speed, temperature, and turbulence intensity at 50 m and the specific humidity at 2m,
# and the addition of subplots of timeline of the KDE values from the overall (inlcuding both the positive and negative Ri regimes) 
# from the wind speed/temperature, wind speed/turbulence intensity, and temperature/specific humidity bi-kde analyses
# also add the KDE values for the wind speed @ 50 m and specific humidity at 2m

# Attach the temperature KDE before sorting to keep each value aligned with its observation.
ds_m2_filtered_sorted = ds_m2_filtered.copy()
ds_m2_filtered_sorted['kde_value'] = bi_kde_values
ds_m2_filtered_sorted['scipy_kde_value'] = scipy_kde_values
ds_m2_filtered_sorted['kde_absolute_difference'] = absolute_difference
ds_m2_filtered_sorted = ds_m2_filtered_sorted.sort_values('datetime_utc')
datetime_utc = ds_m2_filtered_sorted['datetime_utc'].values
wind_speed = ds_m2_filtered_sorted['Avg Avg Wind Speed @ 50m [m/s]'].values
temperature = ds_m2_filtered_sorted['Avg Temperature @ 50m [deg C]'].values
turbulence_intensity = ds_m2_filtered_sorted['Avg Turbulence Intensity @ 50m'].values
specific_humidity = ds_m2_filtered_sorted['Avg Specific Humidity [g/Kg]'].values

kde_line_values = ds_m2_filtered_sorted['kde_value'].values

# Calculate the overall wind speed and turbulence intensity KDE for finite pairs.
ti_pairs = np.vstack([wind_speed, turbulence_intensity])
valid_ti_pairs = np.isfinite(ti_pairs).all(axis=0)
if valid_ti_pairs.sum() < 3:
    raise ValueError("At least three finite wind speed and turbulence intensity pairs are required for a 2D KDE.")
kde_ti = gaussian_kde(ti_pairs[:, valid_ti_pairs], bw_method='silverman')
kde_ti_values = np.full(len(datetime_utc), np.nan)
kde_ti_values[valid_ti_pairs] = kde_ti(ti_pairs[:, valid_ti_pairs])
ds_m2_filtered_sorted['kde_ti_value'] = kde_ti_values

#also get the temperature and specific humidity KDE for finite pairs.
ts_pairs = np.vstack([temperature, specific_humidity])
valid_ts_pairs = np.isfinite(ts_pairs).all(axis=0)
if valid_ts_pairs.sum() < 3:
    raise ValueError("At least three finite temperature and specific humidity pairs are required for a 2D KDE.")
kde_ts = gaussian_kde(ts_pairs[:, valid_ts_pairs], bw_method='silverman')
kde_ts_values = np.full(len(datetime_utc), np.nan)
kde_ts_values[valid_ts_pairs] = kde_ts(ts_pairs[:, valid_ts_pairs])
ds_m2_filtered_sorted['kde_ts_value'] = kde_ts_values

# Calculate the overall wind speed and specific humidity KDE for finite pairs.
ws_sh_pairs = np.vstack([wind_speed, specific_humidity])
valid_ws_sh_pairs = np.isfinite(ws_sh_pairs).all(axis=0)
if valid_ws_sh_pairs.sum() < 3:
    raise ValueError("At least three finite wind speed and specific humidity pairs are required for a 2D KDE.")
kde_ws_sh = gaussian_kde(ws_sh_pairs[:, valid_ws_sh_pairs], bw_method='silverman')
kde_ws_sh_values = np.full(len(datetime_utc), np.nan)
kde_ws_sh_values[valid_ws_sh_pairs] = kde_ws_sh(ws_sh_pairs[:, valid_ws_sh_pairs])
ds_m2_filtered_sorted['kde_ws_sh_value'] = kde_ws_sh_values
sh_pairs = specific_humidity.reshape(1, -1)
valid_sh_pairs = np.isfinite(sh_pairs).all(axis=0)
if valid_sh_pairs.sum() < 3:
    raise ValueError("At least three finite specific humidity values are required for a 1D KDE.")
kde_sh = gaussian_kde(sh_pairs[:, valid_sh_pairs], bw_method='silverman')
kde_sh_values = np.full(len(datetime_utc), np.nan)
kde_sh_values[valid_sh_pairs] = kde_sh(sh_pairs[:, valid_sh_pairs])
ds_m2_filtered_sorted['kde_sh_value'] = kde_sh_values

# Calculate which months have the lowest and highest wind speed/temperature KDE values.
ds_m2_filtered_sorted['month'] = pd.to_datetime(ds_m2_filtered_sorted['datetime_utc']).dt.month
ds_m2_filtered_sorted['month_name'] = pd.to_datetime(ds_m2_filtered_sorted['datetime_utc']).dt.strftime('%B')

monthly_kde_mean = ds_m2_filtered_sorted.groupby(['month', 'month_name'])['kde_ws_sh_value'].mean()
month_highest_kde = monthly_kde_mean.idxmax()[1]  # Get month name
month_lowest_kde = monthly_kde_mean.idxmin()[1]   # Get month name
max_kde = monthly_kde_mean.max()
min_kde = monthly_kde_mean.min()

print(f"Month with highest mean wind speed/specific humidity KDE value: {month_highest_kde} ({max_kde:.6e})")
print(f"Month with lowest mean wind speed/specific humidity KDE value: {month_lowest_kde} ({min_kde:.6e})")

# Create figure with subplots
fig, (ax1, ax2, ax3, ax4, ax5, ax6, ax7, ax8) = plt.subplots(
    8, 1, figsize=(18, 20), sharex=True, constrained_layout=True
)

consecutive = np.diff(datetime_utc) == np.timedelta64(1, 'h')
gap_indices = np.flatnonzero(~consecutive) + 1
plot_datetime = np.insert(datetime_utc, gap_indices, datetime_utc[gap_indices])


# Subplot 1: Wind Speed at 50m
ax1.plot(plot_datetime, np.insert(wind_speed, gap_indices, np.nan), color='blue', label='Wind Speed at 50m', linewidth=1)
ax1.set_ylabel('WS (m/s)', fontsize=10)
ax1.legend(loc='upper left')

# Subplot 2: Temperature at 50m
ax2.plot(plot_datetime, np.insert(temperature, gap_indices, np.nan), color='red', label='Temperature at 50m', linewidth=1)
ax2.set_ylabel('T (°C)', fontsize=10)
ax2.legend(loc='upper left')
# Subplot 3: Turbulence intensity at 50m
ax3.plot(plot_datetime, np.insert(turbulence_intensity, gap_indices, np.nan), color='purple', label='Turbulence Intensity at 50m', linewidth=1)
ax3.set_ylabel('TI', fontsize=10)
ax3.legend(loc='upper left')

# Subplot 4: Specific Humidity at 2m
ax4.plot(plot_datetime, np.insert(specific_humidity, gap_indices, np.nan), color='green', label='Specific Humidity at 2m', linewidth=1)
ax4.set_ylabel('SH (g/Kg)', fontsize=10)
ax4.legend(loc='upper left')

# Subplot 5: Wind Speed/Specific Humidity KDE value
ax5.plot(plot_datetime, np.insert(ds_m2_filtered_sorted['kde_ws_sh_value'].values, gap_indices, np.nan), linewidth=1)
ax5.set_ylabel('KDE', fontsize=10)
ax5.legend(loc='upper left')
fig.suptitle('Time Series and Bivariate KDE Values (Jan 1 - Nov 1, 2026)',
             fontsize=12, fontweight='bold')

# Subplot 6: Wind Speed/Temperature KDE value
ax6.plot(plot_datetime, np.insert(ds_m2_filtered_sorted['kde_value'].values, gap_indices, np.nan), linewidth=1)
ax6.set_ylabel('KDE', fontsize=10)
ax6.legend(loc='upper left')

# Subplot 7: Wind Speed/Turbulence Intensity KDE value
ax7.plot(plot_datetime, np.insert(ds_m2_filtered_sorted['kde_ti_value'].values, gap_indices, np.nan), linewidth=1)
ax7.set_ylabel('KDE', fontsize=10)
ax7.legend(loc='upper left')

# Subplot 8: Temperature/Specific Humidity KDE value
ax8.plot(plot_datetime, np.insert(ds_m2_filtered_sorted['kde_ts_value'].values, gap_indices, np.nan), linewidth=1)
ax8.set_ylabel('KDE', fontsize=10)
ax8.legend(loc='upper left')

# Use RdYlGn colormap for smooth gradient from red (low) to yellow (medium) to green (high)
cmap = plt.cm.RdYlGn
norm = mcolors.Normalize(vmin=0, vmax=1)

def plot_kde_timeline(ax, values, ylabel, label, timestamps=datetime_utc,
                      consecutive_steps=consecutive, normalization_values=None):
    finite = np.isfinite(values)
    if normalization_values is None:
        normalization_values = values
    finite_reference = np.isfinite(normalization_values)
    value_norm = mcolors.Normalize(vmin=normalization_values[finite_reference].min(),
                                   vmax=normalization_values[finite_reference].max())
    normalized = value_norm(values)
    dates = mdates.date2num(timestamps)
    points = np.column_stack((dates, values))
    segments = np.stack((points[:-1], points[1:]), axis=1)
    valid_segments = finite[:-1] & finite[1:] & consecutive_steps
    lines = LineCollection(segments[valid_segments], cmap=cmap, norm=norm, linewidth=1.5)
    lines.set_array(normalized[:-1][valid_segments])
    ax.add_collection(lines)
    ax.update_datalim(points[finite])
    ax.autoscale_view()
    ax.plot([], [], color=cmap(0.7), label=label)
    ax.set_ylabel(ylabel, fontsize=10)
    ax.legend(loc='upper left')

plot_kde_timeline(ax5, kde_ws_sh_values, 'WS + SH KDE', 'KDE')
plot_kde_timeline(ax6, kde_line_values, 'WS + T KDE', 'KDE')
plot_kde_timeline(ax7, kde_ti_values, 'WS + TI KDE', 'KDE')
plot_kde_timeline(ax8, kde_ts_values, 'T + SH KDE', 'KDE')

## double shcek if the correct KDE values are being used for each subplot

ax8.set_xlabel('Month (UTC)', fontsize=11)
ax8.xaxis.set_major_formatter(mdates.DateFormatter('%b'))
ax8.xaxis.set_major_locator(mdates.MonthLocator())
for ax in (ax1, ax2, ax3, ax4, ax5, ax6, ax7, ax8):
    ax.grid(True, alpha=0.3)

# Add colorbar to show gradient scale
sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
sm.set_array([])
cbar = fig.colorbar(sm, ax=(ax1, ax2, ax3, ax4, ax5, ax6, ax7, ax8), orientation='horizontal', pad=0.06, fraction=0.04)
cbar.set_label('KDE normalized within each series (0=Low, 1=High)', fontsize=10)

# Align all subplots to have the same x-axis limits
x_min = datetime_utc.min()
x_max = datetime_utc.max()
for ax in (ax1, ax2, ax3, ax4, ax5, ax6, ax7, ax8):
    ax.set_xlim(x_min, x_max)

plt.show()
#########################################################
# create a similar timeline plot for the atmospheric and KDE values but for May 7,2026 
# from 00:00 - 23:00 UTC.

#but first upload the 1-min M2 data for May 7, 2026

dp_may7 = "C:/Users/kwilde/OneDrive - NLR/Documents"
df_may7 = f'{dp_may7}/M2_1min_MAY072026_Datapull.xlsx'

#read the file 
#read_excel is slow, so cache it as a pickle and reuse it until the Excel file changes
cache_m2 = df_may7.replace('.xlsx', '_cache.pkl')
if os.path.exists(cache_m2) and os.path.getmtime(cache_m2) > os.path.getmtime(df_may7):
    ds_m2 = pd.read_pickle(cache_m2)
else:
    ds_m2 = pd.read_excel(df_may7)
    ds_m2.to_pickle(cache_m2)

print("Number of raw data points:", len(ds_m2))

#Convert to UTC 
#The current M2 data is in MST to UTC is +7 hours
#establish the regular datetime index to be readable
mst_time = pd.to_datetime(ds_m2['DATE (MM/DD/YYYY)']).astype(str) + ' ' + ds_m2['MST'].astype(str)

ds_m2['datetime'] = pd.to_datetime(mst_time)
ds_m2['datetime_utc'] = ds_m2['datetime'] + pd.Timedelta(hours=7)

#Getting thedata quality mesh for the M2 dataset
status_code = ds_m2['EFM Status Code']
#make a mask for good quality code
#that skips the poor quality data (EFM Status Code > 10 )
good_quality_mask = status_code <= 10
ds_m2 = ds_m2.loc[good_quality_mask]

#read to see if the quality filtering worked correctly
# print(ds_m2[['Avg EFM Status Code']].head())
# Quality mesh works !!

# Another filter through the dataset is for it to skip over unrealisitic values like '-99999'
ds_m2 = ds_m2.replace(-99999, np.nan)

# Remove complete runs of three or more minute readings that are flat in any variable.
# NOTE: THE SPECIFIC HUMIDITY IS AT 2m height, while other variables are at 50m
flat_threshold = 3  # consecutive minute readings
flat_tolerance = 1e-6
flat_columns = [
    'Temperature @ 50m [deg C]',
    'Specific Humidity [g/Kg]',
    'Avg Wind Speed @ 50m [m/s]',
    'Turbulence Intensity @ 50m',
    'Richardson Number (2-50m)',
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
ds_m2_filtered = ds_m2.copy()
print("Filtered dataset created." , ds_m2_filtered.head())
print("Number of data points in filtered dataset:", len(ds_m2_filtered))


may7_start = pd.Timestamp('2026-05-07 00:00:00')
may7_end = pd.Timestamp('2026-05-08 00:00:00')
may7_mask = (ds_m2_filtered['datetime_utc'] >= may7_start) & (ds_m2_filtered['datetime_utc'] < may7_end)
may7_data = ds_m2_filtered.loc[may7_mask]
if may7_data.empty:
    raise ValueError("No observations are available for May 7, 2026 (UTC).")

# Average the filtered minute observations in each 10-minute interval.
may7_columns = [
    'Avg Wind Speed @ 50m [m/s]',
    'Temperature @ 50m [deg C]',
    'Turbulence Intensity @ 50m',
    'Specific Humidity [g/Kg]',
]
may7_resampled = may7_data.set_index('datetime_utc')[may7_columns].resample('10min').mean()
may7_resampled = may7_resampled.reindex(pd.date_range(may7_start, may7_end, freq='10min', inclusive='left'))
may7_datetime = may7_resampled.index.to_numpy()
wind_speed = may7_resampled['Avg Wind Speed @ 50m [m/s]'].to_numpy()
temperature = may7_resampled['Temperature @ 50m [deg C]'].to_numpy()
turbulence_intensity = may7_resampled['Turbulence Intensity @ 50m'].to_numpy()
specific_humidity = may7_resampled['Specific Humidity [g/Kg]'].to_numpy()

may7_consecutive = np.diff(may7_datetime) == np.timedelta64(10, 'm')
may7_gap_indices = np.flatnonzero(~may7_consecutive) + 1
may7_plot_datetime = np.insert(may7_datetime, may7_gap_indices, may7_datetime[may7_gap_indices])

# Evaluate the existing hourly-data KDE models at the 10-minute average pairs.
def evaluate_may7_kde(model, first, second):
    pairs = np.vstack((first, second))
    valid = np.isfinite(pairs).all(axis=0)
    values = np.full(pairs.shape[1], np.nan)
    if valid.any():
        values[valid] = model(pairs[:, valid])
    return values

may7_kde_ws_sh_values = evaluate_may7_kde(kde_ws_sh, wind_speed, specific_humidity)
may7_kde_line_values = evaluate_may7_kde(kde, wind_speed, temperature)
may7_kde_ti_values = evaluate_may7_kde(kde_ti, wind_speed, turbulence_intensity)
may7_kde_ts_values = evaluate_may7_kde(kde_ts, temperature, specific_humidity)

#plotting the May 7 values and KDE values in 10-min intervals
may7_fig, may7_axes = plt.subplots(8, 1, figsize=(14, 16), sharex=True, constrained_layout=True)
may7_fig.suptitle('Time Series and Bivariate KDE Values (May 7, 2026 UTC)',
                  fontsize=12, fontweight='bold')

for ax, values, ylabel, label, color in zip(
    may7_axes[:4],
    (wind_speed, temperature, turbulence_intensity, specific_humidity),
    ('WS (m/s)', 'T (°C)', 'TI', 'SH (g/Kg)'),
    ('Wind Speed at 50m', 'Temperature at 50m', 'Turbulence Intensity at 50m',
     'Specific Humidity at 2m'),
    ('blue', 'red', 'purple', 'green'),
):
    ax.plot(may7_plot_datetime, np.insert(values, may7_gap_indices, np.nan),
            color=color, label=label, linewidth=1)
    ax.set_ylabel(ylabel, fontsize=10)
    ax.legend(loc='upper left')

for ax, values, ylabel in zip(
    may7_axes[4:],
    (may7_kde_ws_sh_values, may7_kde_line_values, may7_kde_ti_values, may7_kde_ts_values),
    ('WS + SH KDE', 'WS + T KDE', 'WS + TI KDE', 'T + SH KDE'),
):
    may7_values = values
    ax.plot(may7_plot_datetime, np.insert(may7_values, may7_gap_indices, np.nan), linewidth=1)
    if np.isfinite(may7_values).any():
        plot_kde_timeline(ax, may7_values, ylabel, 'KDE', may7_datetime,
                          may7_consecutive, may7_values)
    else:
        print(f"No finite {ylabel} values are available for May 7, 2026 (UTC).")
        ax.set_ylabel(ylabel, fontsize=10)

may7_axes[-1].set_xlabel('Hour (UTC)', fontsize=11)
may7_axes[-1].xaxis.set_major_formatter(mdates.DateFormatter('%H:%M', tz=mdates.UTC))
may7_axes[-1].xaxis.set_major_locator(mdates.HourLocator(byhour=range(0, 24, 2), tz=mdates.UTC))
for ax in may7_axes:
    ax.grid(True, alpha=0.3)
    ax.set_xlim(may7_start, may7_end)

may7_cbar = may7_fig.colorbar(sm, ax=may7_axes, orientation='horizontal', pad=0.06, fraction=0.04)
may7_cbar.set_label('KDE normalized within each series (0=Low, 1=High)', fontsize=10)
plt.show()
#########################################################
# do the same for July 23 - 29, 2026 (UTC).
# july23_start = pd.Timestamp('2026-07-23 00:00:00')
# july30_start = pd.Timestamp('2026-07-30 00:00:00')
# july23_mask = (datetime_utc >= july23_start) & (datetime_utc < july30_start)
# july23_datetime = datetime_utc[july23_mask]
# if july23_datetime.size == 0:
#     raise ValueError("No observations are available for July 23-29, 2026 (UTC).")

# july23_consecutive = np.diff(july23_datetime) == np.timedelta64(1, 'h')
# july23_gap_indices = np.flatnonzero(~july23_consecutive) + 1
# july23_plot_datetime = np.insert(july23_datetime, july23_gap_indices, july23_datetime[july23_gap_indices])
# july23_fig, july23_axes = plt.subplots(8, 1, figsize=(14, 16), sharex=True, constrained_layout=True)
# july23_fig.suptitle('Time Series and Bivariate KDE Values (July 23-29, 2026 UTC)',
#                   fontsize=12, fontweight='bold')
# for ax, values, ylabel, label, color in zip(
#     july23_axes[:4],
#     (wind_speed, temperature, turbulence_intensity, specific_humidity),
#     ('WS (m/s)', 'T (°C)', 'TI', 'SH (g/Kg)'),
#     ('Wind Speed at 50m', 'Temperature at 50m', 'Turbulence Intensity at 50m',
#      'Specific Humidity at 2m'),
#     ('blue', 'red', 'purple', 'green'),
# ):
#     ax.plot(july23_plot_datetime, np.insert(values[july23_mask], july23_gap_indices, np.nan),
#             color=color, label=label, linewidth=1)
#     ax.set_ylabel(ylabel, fontsize=10)
#     ax.legend(loc='upper left')

# for ax, values, ylabel in zip(
#     july23_axes[4:],
#     (kde_ws_sh_values, kde_line_values, kde_ti_values, kde_ts_values),
#     ('WS + SH KDE', 'WS + T KDE', 'WS + TI KDE', 'T + SH KDE'),
# ):
#     july23_values = values[july23_mask]
#     ax.plot(july23_plot_datetime, np.insert(july23_values, july23_gap_indices, np.nan), linewidth=1)
#     if np.isfinite(july23_values).any():
#         plot_kde_timeline(ax, july23_values, ylabel, 'KDE', july23_datetime,
#                           july23_consecutive, values)
#     else:
#         print(f"No finite {ylabel} values are available for July 23-29, 2026 (UTC).")
#         ax.set_ylabel(ylabel, fontsize=10)

# july23_axes[-1].set_xlabel('Hour (UTC)', fontsize=10, rotation=0)
# july23_axes[-1].xaxis.set_major_formatter(mdates.DateFormatter('%H:%M', tz=mdates.UTC))
# july23_axes[-1].xaxis.set_major_locator(mdates.HourLocator(byhour=range(0, 24, 6), tz=mdates.UTC))
# for ax in july23_axes:
#     ax.grid(True, alpha=0.3)
#     ax.set_xlim(july23_start, july30_start - pd.Timedelta(hours=1))

# july23_cbar = july23_fig.colorbar(sm, ax=july23_axes, orientation='horizontal', pad=0.06, fraction=0.04)
# july23_cbar.set_label('KDE normalized within each series (0=Low, 1=High)', fontsize=10)
# plt.show()
#########################################################
#########################################################
# # Export the filtered observations and their KDE values for Jan 1 through Nov 1 (UTC).
# export_dates = (
#     (ds_m2_filtered_sorted['datetime_utc'] >= '2026-01-01')
#     & (ds_m2_filtered_sorted['datetime_utc'] < '2026-11-02')
# )
# csv_data = ds_m2_filtered_sorted.loc[export_dates, [
#     'datetime_utc',
#     'Avg Temperature @ 50m [deg C]',
#     'Avg Specific Humidity [g/Kg]',
#     'Avg Avg Wind Speed @ 50m [m/s]',
#     'Avg Turbulence Intensity @ 50m',
#     'kde_value',
#     'kde_ti_value',
#     'kde_sh_value',
#     'kde_ws_sh_value',
#     'scipy_kde_value',
#     'kde_absolute_difference',
# ]].rename(columns={
#     'datetime_utc': 'Date Time (UTC)',
#     'Avg Temperature @ 50m [deg C]': 'Temperature at 50m (°C)',
#     'Avg Specific Humidity [g/Kg]': 'Specific Humidity at 2m (g/Kg)',
#     'Avg Avg Wind Speed @ 50m [m/s]': 'Wind Speed at 50m (m/s)',
#     'Avg Turbulence Intensity @ 50m': 'Turbulence Intensity at 50m',
#     'kde_value': 'WindSP & Temp KDE',
#     'kde_ti_value': 'WindSP & Turb Int KDE',
#     'kde_sh_value': 'Temp & SH KDE',
#     'kde_ws_sh_value': 'WS & SH KDE',
#     'scipy_kde_value': 'SciPy KDE',
#     'kde_absolute_difference': 'KDE absolute difference',
# })
# if csv_data.empty:
#     raise ValueError("No filtered observations are available for Jan 1 through Nov 1, 2026 (UTC).")
# csv_data['Silverman bandwidth factor'] = kde.factor
# csv_data['H wind speed variance'] = H[0, 0]
# csv_data['H wind speed-temperature covariance'] = H[0, 1]
# csv_data['H temperature variance'] = H[1, 1]

# csv_name = '2026_Jan1_Nov1_wind_temp_ti_kde_50m.csv'
# csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), csv_name)
# csv_data.to_csv(csv_path, index=False)
# print(f"Saved {len(csv_data)} observations to {os.path.abspath(csv_path)}")