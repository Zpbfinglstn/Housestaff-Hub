/** 26.5 -> '26.5', 26.75 -> '26.75': one decimal, two when rounding would hide something. */
export const formatPoints = (value) => value.toFixed(Number.isInteger(Math.round(value * 100) / 10) ? 1 : 2);
