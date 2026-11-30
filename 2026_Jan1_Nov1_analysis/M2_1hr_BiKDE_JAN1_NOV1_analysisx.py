# import necessary libraries
from webbrowser import get

import numpy as np
import xarray as xr
import matplotlib.pyplot as plt
import matplotlib.animation as animation
import pandas as pd 
import matplotlib.dates as mdates
import matplotlib.colors as mcolors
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
flat_threshold = 3  # consecutive hourly readings
flat_tolerance = 1e-6
flat_columns = [
    'Avg Temperature @ 50m [deg C]',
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
ani.save('kernel_orientation.gif', writer='pillow', fps=2)
print("Saved kernel_orientation.gif")
plt.show()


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

