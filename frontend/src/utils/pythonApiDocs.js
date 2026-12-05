/**
 * Structured API documentation and type-inference helpers for the LectureScribe
 * Python Code Cell Editor (Pandas, NumPy, Matplotlib, Seaborn, and DataFrame/Series accessors).
 */

const entry = (name, sig = '', doc = '', kind = 'method') => ({ name, sig, doc, kind });

export const PANDAS_MODULE_API = [
  entry('read_csv', "(filepath_or_buffer, sep=',', header='infer', index_col=None, usecols=None, na_values=None)", 'Read a comma-separated values (CSV) file into a DataFrame.'),
  entry('read_excel', '(io, sheet_name=0, header=0, usecols=None)', 'Read an Excel file (.xlsx/.xls) into a DataFrame.'),
  entry('read_json', "(path_or_buf, orient=None, lines=False)", 'Convert a JSON string or file to a DataFrame or Series.'),
  entry('read_parquet', '(path, columns=None)', 'Load a Parquet object from the file path into a DataFrame.'),
  entry('DataFrame', '(data=None, index=None, columns=None, dtype=None)', 'Create a 2D labeled tabular DataFrame.', 'class'),
  entry('Series', '(data=None, index=None, dtype=None, name=None)', 'Create a 1D labeled array Series.', 'class'),
  entry('concat', '(objs, axis=0, join="outer", ignore_index=False)', 'Concatenate pandas objects along a particular axis.'),
  entry('merge', '(left, right, how="inner", on=None, left_on=None, right_on=None)', 'Merge DataFrame objects with a database-style join.'),
  entry('pivot_table', '(data, values=None, index=None, columns=None, aggfunc="mean", fill_value=None)', 'Create a spreadsheet-style pivot table as a DataFrame.'),
  entry('crosstab', '(index, columns, values=None, aggfunc=None, normalize=False)', 'Compute a simple cross-tabulation of two or more factors.'),
  entry('get_dummies', '(data, columns=None, drop_first=False, dtype=None)', 'Convert categorical variable into dummy/indicator variables.'),
  entry('to_datetime', '(arg, errors="raise", format=None)', 'Convert argument to datetime.'),
  entry('to_numeric', '(arg, errors="raise", downcast=None)', 'Convert argument to a numeric type.'),
  entry('cut', '(x, bins, labels=None, right=True)', 'Bin values into discrete intervals.'),
  entry('qcut', '(x, q, labels=None)', 'Quantile-based discretization function.'),
  entry('date_range', '(start=None, end=None, periods=None, freq="D")', 'Return a fixed frequency DatetimeIndex.'),
  entry('melt', '(frame, id_vars=None, value_vars=None, var_name=None, value_name="value")', 'Unpivot a DataFrame from wide to long format.'),
  entry('isna', '(obj)', 'Detect missing values (NaN/None) for an array-like object.'),
  entry('notna', '(obj)', 'Detect non-missing values for an array-like object.'),
  entry('isnull', '(obj)', 'Alias for pd.isna: detect missing values.'),
  entry('notnull', '(obj)', 'Alias for pd.notna: detect non-missing values.'),
  entry('json_normalize', '(data, record_path=None, meta=None)', 'Normalize semi-structured JSON data into a flat table.'),
  entry('set_option', '(pat, value)', 'Set display or behavior option (e.g. display.max_columns).')
];

export const DATAFRAME_API = [
  // Stats & aggregation (frequently used)
  entry('mean', '(axis=0, skipna=True, numeric_only=False)', 'Return the mean of the values over the requested axis.'),
  entry('median', '(axis=0, skipna=True, numeric_only=False)', 'Return the median of the values over the requested axis.'),
  entry('std', '(axis=0, skipna=True, ddof=1, numeric_only=False)', 'Return sample standard deviation over requested axis.'),
  entry('var', '(axis=0, skipna=True, ddof=1, numeric_only=False)', 'Return unbiased variance over requested axis.'),
  entry('sum', '(axis=0, skipna=True, numeric_only=False)', 'Return the sum of the values over the requested axis.'),
  entry('min', '(axis=0, skipna=True, numeric_only=False)', 'Return the minimum of the values over the requested axis.'),
  entry('max', '(axis=0, skipna=True, numeric_only=False)', 'Return the maximum of the values over the requested axis.'),
  entry('count', '(axis=0, numeric_only=False)', 'Count non-NA cells for each column or row.'),
  entry('quantile', '(q=0.5, axis=0, numeric_only=False)', 'Return values at the given quantile over requested axis.'),
  entry('corr', '(method="pearson", numeric_only=False)', 'Compute pairwise correlation of columns (pearson, kendall, spearman).'),
  entry('cov', '(min_periods=None, ddof=1, numeric_only=False)', 'Compute pairwise covariance of columns.'),
  entry('describe', '(percentiles=None, include=None, exclude=None)', 'Generate descriptive statistics (count, mean, std, min, quartiles, max).'),
  entry('agg', '(func, axis=0)', 'Aggregate using one or more operations over the specified axis.'),
  entry('aggregate', '(func, axis=0)', 'Alias for agg().'),
  entry('value_counts', '(subset=None, normalize=False, sort=True, ascending=False)', 'Return a Series containing counts of unique rows.'),
  entry('skew', '(axis=0, skipna=True, numeric_only=False)', 'Return unbiased skew over requested axis.'),
  entry('kurt', '(axis=0, skipna=True, numeric_only=False)', 'Return unbiased kurtosis over requested axis.'),
  entry('cumsum', '(axis=None, skipna=True)', 'Return cumulative sum over a DataFrame or Series axis.'),
  entry('pct_change', '(periods=1)', 'Fractional change between the current and a prior element.'),
  entry('rolling', '(window, min_periods=None, center=False)', 'Provide rolling window calculations.'),
  entry('idxmax', '(axis=0, skipna=True, numeric_only=False)', 'Return index of first occurrence of maximum over requested axis.'),
  entry('idxmin', '(axis=0, skipna=True, numeric_only=False)', 'Return index of first occurrence of minimum over requested axis.'),
  // Inspection
  entry('head', '(n=5)', 'Return the first n rows.'),
  entry('tail', '(n=5)', 'Return the last n rows.'),
  entry('info', '(verbose=None, show_counts=None)', 'Print a concise summary of a DataFrame (dtypes, non-null counts, memory).'),
  entry('shape', '', 'Tuple representing the dimensionality (rows, columns) of the DataFrame.', 'property'),
  entry('columns', '', 'The column labels of the DataFrame.', 'property'),
  entry('index', '', 'The index (row labels) of the DataFrame.', 'property'),
  entry('dtypes', '', 'Return the dtypes in the DataFrame.', 'property'),
  entry('values', '', 'Return a NumPy representation of the DataFrame.', 'property'),
  entry('to_numpy', '(dtype=None, copy=False)', 'Convert the DataFrame to a NumPy array.'),
  entry('sample', '(n=None, frac=None, replace=False, random_state=None)', 'Return a random sample of items from an axis.'),
  entry('nunique', '(axis=0, dropna=True)', 'Count number of distinct elements in specified axis.'),
  // Selection & indexing
  entry('loc', '[row_indexer, col_indexer]', 'Access a group of rows and columns by label(s) or a boolean array.', 'indexer'),
  entry('iloc', '[row_pos, col_pos]', 'Purely integer-location based indexing for selection by position.', 'indexer'),
  entry('at', '[row_label, col_label]', 'Access a single value for a row/column label pair.', 'indexer'),
  entry('iat', '[row_pos, col_pos]', 'Access a single value for a row/column pair by integer position.', 'indexer'),
  entry('query', '(expr, inplace=False)', 'Query the columns of a DataFrame with a boolean expression string.'),
  entry('select_dtypes', '(include=None, exclude=None)', 'Return a subset of columns based on their dtypes (e.g. include="number").'),
  entry('filter', '(items=None, like=None, regex=None, axis=None)', 'Subset rows or columns according to specified index labels.'),
  entry('where', '(cond, other=nan, inplace=False)', 'Replace values where the condition is False.'),
  // Cleaning & transformation
  entry('isna', '()', 'Detect missing values (returns boolean DataFrame).'),
  entry('isnull', '()', 'Alias for isna().'),
  entry('notna', '()', 'Detect existing (non-missing) values.'),
  entry('notnull', '()', 'Alias for notna().'),
  entry('dropna', '(axis=0, how="any", thresh=None, subset=None, inplace=False)', 'Remove missing values.'),
  entry('fillna', '(value=None, method=None, axis=None, inplace=False)', 'Fill NA/NaN values using the specified value or method.'),
  entry('interpolate', '(method="linear", axis=0, inplace=False)', 'Fill NaN values using an interpolation method.'),
  entry('duplicated', '(subset=None, keep="first")', 'Return boolean Series denoting duplicate rows.'),
  entry('drop_duplicates', '(subset=None, keep="first", inplace=False)', 'Return DataFrame with duplicate rows removed.'),
  entry('drop', '(labels=None, axis=0, index=None, columns=None, inplace=False)', 'Drop specified labels from rows or columns.'),
  entry('rename', '(mapper=None, index=None, columns=None, inplace=False)', 'Rename columns or index labels.'),
  entry('astype', '(dtype, copy=None, errors="raise")', 'Cast a pandas object to a specified dtype.'),
  entry('replace', '(to_replace=None, value=None, inplace=False, regex=False)', 'Replace values given in to_replace with value.'),
  entry('apply', '(func, axis=0, raw=False, result_type=None)', 'Apply a function along an axis of the DataFrame.'),
  entry('map', '(func, na_action=None)', 'Apply a function to a DataFrame elementwise.'),
  entry('assign', '(**kwargs)', 'Assign new columns to a DataFrame and return a new copy.'),
  entry('copy', '(deep=True)', 'Make a copy of this object’s indices and data.'),
  entry('round', '(decimals=0)', 'Round a DataFrame to a variable number of decimal places.'),
  entry('clip', '(lower=None, upper=None, axis=None)', 'Trim values at input threshold(s).'),
  // Grouping, sorting & reshaping
  entry('groupby', '(by=None, axis=0, as_index=True, dropna=True)', 'Group DataFrame using a mapper or by a Series of columns.'),
  entry('sort_values', '(by, axis=0, ascending=True, inplace=False, na_position="last")', 'Sort by the values along either axis.'),
  entry('sort_index', '(axis=0, ascending=True, inplace=False)', 'Sort object by labels along an axis.'),
  entry('nlargest', '(n, columns, keep="first")', 'Return the first n rows ordered by columns in descending order.'),
  entry('nsmallest', '(n, columns, keep="first")', 'Return the first n rows ordered by columns in ascending order.'),
  entry('pivot', '(columns, index=None, values=None)', 'Return reshaped DataFrame organized by given index/column values.'),
  entry('pivot_table', '(values=None, index=None, columns=None, aggfunc="mean", fill_value=None)', 'Create a spreadsheet-style pivot table as a DataFrame.'),
  entry('melt', '(id_vars=None, value_vars=None, var_name=None, value_name="value")', 'Unpivot a DataFrame from wide to long format.'),
  entry('merge', '(right, how="inner", on=None, left_on=None, right_on=None)', 'Merge DataFrame with another DataFrame using database-style join.'),
  entry('join', '(other, on=None, how="left", lsuffix="", rsuffix="")', 'Join columns of another DataFrame.'),
  entry('reset_index', '(level=None, drop=False, inplace=False)', 'Reset the index, or a level of it.'),
  entry('set_index', '(keys, drop=True, append=False, inplace=False)', 'Set the DataFrame index using existing columns.'),
  entry('T', '', 'Transpose index and columns.', 'property'),
  entry('transpose', '()', 'Transpose index and columns.'),
  // Plotting & I/O
  entry('plot', '(x=None, y=None, kind="line", figsize=None, title=None)', 'Make plots of Series or DataFrame using Matplotlib.'),
  entry('hist', '(column=None, by=None, bins=10, figsize=None)', 'Make a histogram of the DataFrame’s columns.'),
  entry('boxplot', '(column=None, by=None, figsize=None)', 'Make a box plot from DataFrame columns.'),
  entry('to_csv', '(path_or_buf=None, index=True, sep=",")', 'Write object to a comma-separated values (csv) file.'),
  entry('to_excel', '(excel_writer, sheet_name="Sheet1", index=True)', 'Write object to an Excel sheet.'),
  entry('to_json', '(path_or_buf=None, orient=None)', 'Convert the object to a JSON string.'),
  entry('to_dict', '(orient="dict")', 'Convert the DataFrame to a dictionary.')
];

export const SERIES_API = [
  entry('mean', '(skipna=True)', 'Return the mean of the Series values.'),
  entry('median', '(skipna=True)', 'Return the median of the Series values.'),
  entry('std', '(skipna=True, ddof=1)', 'Return sample standard deviation of the Series.'),
  entry('var', '(skipna=True, ddof=1)', 'Return unbiased variance of the Series.'),
  entry('sum', '(skipna=True)', 'Return the sum of the Series values.'),
  entry('min', '(skipna=True)', 'Return the minimum of the Series values.'),
  entry('max', '(skipna=True)', 'Return the maximum of the Series values.'),
  entry('count', '()', 'Return number of non-NA/null observations in the Series.'),
  entry('quantile', '(q=0.5)', 'Return value at the given quantile.'),
  entry('describe', '()', 'Generate descriptive statistics for the Series.'),
  entry('value_counts', '(normalize=False, sort=True, ascending=False, dropna=True)', 'Return a Series containing counts of unique values.'),
  entry('unique', '()', 'Return unique values of Series object as a NumPy array.'),
  entry('nunique', '(dropna=True)', 'Return number of unique elements in the Series.'),
  entry('head', '(n=5)', 'Return the first n rows.'),
  entry('tail', '(n=5)', 'Return the last n rows.'),
  entry('isna', '()', 'Detect missing values.'),
  entry('isnull', '()', 'Alias for isna().'),
  entry('notna', '()', 'Detect existing (non-missing) values.'),
  entry('dropna', '(inplace=False)', 'Return a new Series with missing values removed.'),
  entry('fillna', '(value=None, method=None, inplace=False)', 'Fill NA/NaN values using the specified value.'),
  entry('astype', '(dtype)', 'Cast Series to a specified dtype.'),
  entry('replace', '(to_replace=None, value=None)', 'Replace values given in to_replace with value.'),
  entry('map', '(arg, na_action=None)', 'Map values of Series according to an input mapping or function.'),
  entry('apply', '(func)', 'Invoke function on values of Series.'),
  entry('sort_values', '(ascending=True, inplace=False)', 'Sort by the values.'),
  entry('nlargest', '(n=5, keep="first")', 'Return the largest n elements.'),
  entry('nsmallest', '(n=5, keep="first")', 'Return the smallest n elements.'),
  entry('isin', '(values)', 'Whether elements in Series are contained in values.'),
  entry('between', '(left, right, inclusive="both")', 'Return boolean Series equivalent to left <= series <= right.'),
  entry('clip', '(lower=None, upper=None)', 'Trim values at input threshold(s).'),
  entry('round', '(decimals=0)', 'Round each value in a Series to the given number of decimals.'),
  entry('cumsum', '(skipna=True)', 'Return cumulative sum over the Series.'),
  entry('pct_change', '(periods=1)', 'Fractional change between current and prior element.'),
  entry('rolling', '(window, min_periods=None)', 'Provide rolling window calculations.'),
  entry('str', '', 'Vectorized string functions accessor (e.g. .str.lower(), .str.contains()).', 'property'),
  entry('dt', '', 'Datetime-like properties accessor (e.g. .dt.year, .dt.month).', 'property'),
  entry('plot', '(kind="line", title=None)', 'Make plots of Series using Matplotlib.'),
  entry('hist', '(bins=10)', 'Draw histogram of the input Series.'),
  entry('to_list', '()', 'Return a list of the values.'),
  entry('to_numpy', '(dtype=None)', 'Convert the Series to a NumPy ndarray.'),
  entry('to_frame', '(name=None)', 'Convert Series to DataFrame.')
];

export const STR_ACCESSOR_API = [
  entry('lower', '()', 'Convert strings in the Series to lowercase.'),
  entry('upper', '()', 'Convert strings in the Series to uppercase.'),
  entry('strip', '(to_strip=None)', 'Remove leading and trailing characters.'),
  entry('contains', '(pat, case=True, na=None, regex=True)', 'Test if pattern or regex is contained within each string.'),
  entry('replace', '(pat, repl, n=-1, case=None, regex=False)', 'Replace each occurrence of pattern/regex in the Series.'),
  entry('split', '(pat=None, n=-1, expand=False)', 'Split strings around given separator/delimiter.'),
  entry('extract', '(pat, flags=0, expand=True)', 'Extract capture groups in the regex pat as columns.'),
  entry('startswith', '(pat, na=None)', 'Test if the start of each string element matches a pattern.'),
  entry('endswith', '(pat, na=None)', 'Test if the end of each string element matches a pattern.'),
  entry('len', '()', 'Compute the length of each string element.')
];

export const DT_ACCESSOR_API = [
  entry('year', '', 'The year of the datetime.', 'property'),
  entry('month', '', 'The month as January=1, December=12.', 'property'),
  entry('day', '', 'The day of the datetime.', 'property'),
  entry('hour', '', 'The hours of the datetime.', 'property'),
  entry('dayofweek', '', 'The day of the week with Monday=0, Sunday=6.', 'property'),
  entry('day_name', '()', 'Return the day names with specified locale.'),
  entry('quarter', '', 'The quarter of the date.', 'property'),
  entry('date', '', 'Returns numpy array of python datetime.date objects.', 'property'),
  entry('strftime', '(date_format)', 'Convert to Index using specified date_format.')
];

export const GROUPBY_API = [
  entry('mean', '(numeric_only=False)', 'Compute mean of groups, excluding missing values.'),
  entry('sum', '(numeric_only=False)', 'Compute sum of group values.'),
  entry('count', '()', 'Compute count of group, excluding missing values.'),
  entry('size', '()', 'Compute group sizes (including NaN).'),
  entry('median', '(numeric_only=False)', 'Compute median of groups.'),
  entry('std', '(ddof=1, numeric_only=False)', 'Compute standard deviation of groups.'),
  entry('min', '(numeric_only=False)', 'Compute min of group values.'),
  entry('max', '(numeric_only=False)', 'Compute max of group values.'),
  entry('agg', '(func, *args, **kwargs)', 'Aggregate using one or more operations per group.'),
  entry('describe', '()', 'Generate descriptive statistics for each group.'),
  entry('first', '(numeric_only=False)', 'Compute the first entry of each column within each group.'),
  entry('last', '(numeric_only=False)', 'Compute the last entry of each column within each group.'),
  entry('nunique', '(dropna=True)', 'Return number of unique elements per group.'),
  entry('transform', '(func, *args, **kwargs)', 'Call function producing a same-indexed object on each group.'),
  entry('apply', '(func, *args, **kwargs)', 'Apply function group-wise and combine the results.')
];

export const NUMPY_API = [
  entry('array', '(object, dtype=None)', 'Create a NumPy ndarray.'),
  entry('zeros', '(shape, dtype=float)', 'Return a new array of given shape filled with zeros.'),
  entry('ones', '(shape, dtype=float)', 'Return a new array of given shape filled with ones.'),
  entry('arange', '(start, stop, step=1, dtype=None)', 'Return evenly spaced values within a given interval.'),
  entry('linspace', '(start, stop, num=50, endpoint=True)', 'Return evenly spaced numbers over a specified interval.'),
  entry('mean', '(a, axis=None)', 'Compute the arithmetic mean along the specified axis.'),
  entry('median', '(a, axis=None)', 'Compute the median along the specified axis.'),
  entry('std', '(a, axis=None, ddof=0)', 'Compute the standard deviation along the specified axis.'),
  entry('var', '(a, axis=None, ddof=0)', 'Compute the variance along the specified axis.'),
  entry('sum', '(a, axis=None)', 'Sum of array elements over a given axis.'),
  entry('dot', '(a, b)', 'Dot product of two arrays.'),
  entry('reshape', '(a, newshape)', 'Give a new shape to an array without changing its data.'),
  entry('where', '(condition, x, y)', 'Return elements chosen from x or y depending on condition.'),
  entry('random', '', 'Random sampling submodule (e.g. np.random.seed, np.random.normal).', 'module'),
  entry('log', '(x)', 'Natural logarithm, element-wise.'),
  entry('exp', '(x)', 'Calculate the exponential of all elements in the input array.'),
  entry('sqrt', '(x)', 'Return the non-negative square-root of an array, element-wise.')
];

export const PLT_API = [
  entry('figure', '(figsize=None, dpi=None)', 'Create a new figure, or activate an existing figure.'),
  entry('subplots', '(nrows=1, ncols=1, figsize=None)', 'Create a figure and a set of subplots.'),
  entry('plot', '(*args, label=None, color=None, linestyle="-")', 'Plot y versus x as lines and/or markers.'),
  entry('scatter', '(x, y, s=None, c=None, alpha=None, label=None)', 'A scatter plot of y vs. x.'),
  entry('bar', '(x, height, width=0.8, color=None)', 'Make a bar plot.'),
  entry('hist', '(x, bins=None, density=False, alpha=None)', 'Compute and plot a histogram.'),
  entry('imshow', '(X, cmap=None)', 'Display data as an image on a 2D regular raster.'),
  entry('title', '(label, fontsize=None)', 'Set a title for the Axes.'),
  entry('xlabel', '(xlabel, fontsize=None)', 'Set the label for the x-axis.'),
  entry('ylabel', '(ylabel, fontsize=None)', 'Set the label for the y-axis.'),
  entry('legend', '(loc="best")', 'Place a legend on the Axes.'),
  entry('grid', '(visible=True, alpha=0.3)', 'Configure the grid lines.'),
  entry('tight_layout', '()', 'Adjust the padding between and around subplots.'),
  entry('show', '()', 'Display all open figures.')
];

export const SNS_API = [
  entry('scatterplot', '(data=None, x=None, y=None, hue=None)', 'Draw a scatter plot with semantic groupings.'),
  entry('lineplot', '(data=None, x=None, y=None, hue=None)', 'Draw a line plot with confidence intervals.'),
  entry('histplot', '(data=None, x=None, bins="auto", kde=False)', 'Plot univariate or bivariate histograms.'),
  entry('boxplot', '(data=None, x=None, y=None, hue=None)', 'Draw a box plot to show distributions.'),
  entry('violinplot', '(data=None, x=None, y=None, hue=None)', 'Draw a combination of boxplot and kernel density estimate.'),
  entry('heatmap', '(data, annot=False, fmt=".2g", cmap=None)', 'Plot rectangular data as a color-encoded matrix.'),
  entry('pairplot', '(data, hue=None, diag_kind="auto")', 'Plot pairwise relationships in a dataset.'),
  entry('countplot', '(data=None, x=None, y=None, hue=None)', 'Show the counts of observations in each categorical bin.'),
  entry('regplot', '(data=None, x=None, y=None)', 'Plot data and a linear regression model fit.'),
  entry('set_theme', '(style="darkgrid", palette="deep")', 'Set aspects of the visual theme for all matplotlib and seaborn plots.')
];

export const API_CATALOG_BY_TYPE = {
  pd: PANDAS_MODULE_API,
  DataFrame: DATAFRAME_API,
  Series: SERIES_API,
  str: STR_ACCESSOR_API,
  dt: DT_ACCESSOR_API,
  groupby: GROUPBY_API,
  np: NUMPY_API,
  plt: PLT_API,
  sns: SNS_API
};

const DEFAULT_VAR_TYPES = {
  pd: 'pd',
  pandas: 'pd',
  np: 'np',
  numpy: 'np',
  plt: 'plt',
  sns: 'sns',
  df: 'DataFrame',
  data: 'DataFrame',
  dataset: 'DataFrame',
  frame: 'DataFrame',
  table: 'DataFrame',
  train: 'DataFrame',
  test: 'DataFrame',
  train_df: 'DataFrame',
  test_df: 'DataFrame',
  X: 'DataFrame',
  X_train: 'DataFrame',
  X_test: 'DataFrame',
  y: 'Series',
  y_train: 'Series',
  y_test: 'Series',
  series: 'Series',
  ser: 'Series'
};

const DF_RETURNING_METHODS = new Set([
  'head', 'tail', 'dropna', 'fillna', 'drop', 'drop_duplicates', 'rename',
  'astype', 'replace', 'sort_values', 'sort_index', 'reset_index', 'set_index',
  'assign', 'copy', 'query', 'select_dtypes', 'filter', 'merge', 'join',
  'pivot', 'pivot_table', 'melt', 'sample', 'nlargest', 'nsmallest',
  'describe', 'corr', 'cov', 'clip', 'round', 'transpose', 'T', 'where'
]);

/**
 * Infer variable -> API type mappings from all notebook code cells.
 */
export function inferNotebookTypes(allCode = '') {
  const varTypes = { ...DEFAULT_VAR_TYPES };
  const lines = String(allCode || '').split('\n');

  for (const line of lines) {
    const pdAlias = line.match(/^\s*import\s+pandas\s+as\s+([A-Za-z_]\w*)/);
    if (pdAlias) varTypes[pdAlias[1]] = 'pd';
    const npAlias = line.match(/^\s*import\s+numpy\s+as\s+([A-Za-z_]\w*)/);
    if (npAlias) varTypes[npAlias[1]] = 'np';
    const pltAlias = line.match(/^\s*import\s+matplotlib\.pyplot\s+as\s+([A-Za-z_]\w*)/);
    if (pltAlias) varTypes[pltAlias[1]] = 'plt';
    const snsAlias = line.match(/^\s*import\s+seaborn\s+as\s+([A-Za-z_]\w*)/);
    if (snsAlias) varTypes[snsAlias[1]] = 'sns';

    // Tuple unpack from train_test_split
    const splitMatch = line.match(/^\s*([A-Za-z_]\w*)\s*,\s*([A-Za-z_]\w*)\s*,\s*([A-Za-z_]\w*)\s*,\s*([A-Za-z_]\w*)\s*=\s*train_test_split\s*\(/);
    if (splitMatch) {
      varTypes[splitMatch[1]] = 'DataFrame';
      varTypes[splitMatch[2]] = 'DataFrame';
      varTypes[splitMatch[3]] = 'Series';
      varTypes[splitMatch[4]] = 'Series';
      continue;
    }

    const assign = line.match(/^\s*([A-Za-z_]\w*)\s*=\s*(.+)$/);
    if (!assign) continue;
    const [, lhs, rhsRaw] = assign;
    const rhs = rhsRaw.trim();

    if (/^[A-Za-z_]\w*\.(?:read_csv|read_excel|read_json|read_parquet|DataFrame|concat|merge|pivot_table|crosstab|get_dummies|melt|json_normalize)\s*\(/.test(rhs)) {
      varTypes[lhs] = 'DataFrame';
    } else if (/^[A-Za-z_]\w*\.Series\s*\(/.test(rhs)) {
      varTypes[lhs] = 'Series';
    } else if (/^([A-Za-z_]\w*)\s*\[\s*['"][^'"]+['"]\s*\]\s*$/.test(rhs)) {
      const base = rhs.match(/^([A-Za-z_]\w*)/)[1];
      if (varTypes[base] === 'DataFrame') {
        varTypes[lhs] = 'Series';
      }
    } else if (/^([A-Za-z_]\w*)\.groupby\s*\(/.test(rhs)) {
      varTypes[lhs] = 'groupby';
    } else {
      const chainMatch = rhs.match(/^([A-Za-z_]\w*)\.([A-Za-z_]\w*)/);
      if (chainMatch && varTypes[chainMatch[1]] === 'DataFrame' && DF_RETURNING_METHODS.has(chainMatch[2])) {
        varTypes[lhs] = 'DataFrame';
      }
    }
  }

  return varTypes;
}

/**
 * Resolve the API type of an expression immediately preceding a dot (e.g. `data`, `df['A']`, `df.groupby('A')`, `df['A'].str`).
 */
export function resolveExpressionType(exprBeforeDot = '', varTypes = DEFAULT_VAR_TYPES) {
  const expr = String(exprBeforeDot || '').trim();
  if (!expr) return null;

  // Chained accessors: .str, .dt
  if (/\.str$/.test(expr)) return 'str';
  if (/\.dt$/.test(expr)) return 'dt';

  // .groupby(...)
  if (/\.groupby\s*\([^()]*\)$/.test(expr)) return 'groupby';

  // df['col'] or df["col"] -> Series; df[['a', 'b']] -> DataFrame
  if (/\[\s*\[[^\]]*\]\s*\]$/.test(expr)) return 'DataFrame';
  const bracketMatch = expr.match(/([A-Za-z_]\w*)\s*\[\s*['"][^'"]*['"]\s*\]$/);
  if (bracketMatch) {
    const baseType = varTypes[bracketMatch[1]];
    if (baseType === 'DataFrame' || !baseType) return 'Series';
  }

  // Chained DataFrame method call like df.dropna()
  const methodCallMatch = expr.match(/([A-Za-z_]\w*)(?:\.[A-Za-z_]\w*\([^()]*\))*\.([A-Za-z_]\w*)\s*\([^()]*\)$/);
  if (methodCallMatch) {
    const [, rootVar, lastMethod] = methodCallMatch;
    if (varTypes[rootVar] === 'DataFrame' && DF_RETURNING_METHODS.has(lastMethod)) {
      return 'DataFrame';
    }
  }

  // Simple identifier
  const identMatch = expr.match(/([A-Za-z_]\w*)$/);
  if (identMatch) {
    const name = identMatch[1];
    if (varTypes[name]) return varTypes[name];
    if (/(?:^df|_df$|data|dataset|table|frame)/i.test(name)) return 'DataFrame';
  }

  return null;
}

/**
 * Find an active function call signature at caretPos, e.g. `pd.read_csv(|` or `df.mean(|`.
 */
export function findActiveCallSignature(text = '', caretPos = 0, varTypes = DEFAULT_VAR_TYPES) {
  const before = String(text || '').slice(0, caretPos);
  // Walk backward to find the nearest unclosed '('
  let depth = 0;
  let openIdx = -1;
  for (let i = before.length - 1; i >= 0; i -= 1) {
    const ch = before[i];
    if (ch === ')') depth += 1;
    else if (ch === '(') {
      if (depth === 0) {
        openIdx = i;
        break;
      }
      depth -= 1;
    }
  }
  if (openIdx < 0) return null;

  const callHead = before.slice(0, openIdx).trimEnd();
  const memberCall = callHead.match(/([A-Za-z_][\w\[\]'"().\s]*)\.([A-Za-z_]\w*)$/);
  if (!memberCall) return null;

  const [, rawObj, methodName] = memberCall;
  const objType = resolveExpressionType(rawObj, varTypes);
  if (!objType || !API_CATALOG_BY_TYPE[objType]) return null;

  const found = API_CATALOG_BY_TYPE[objType].find((e) => e.name === methodName);
  if (!found || !found.sig) return null;

  return {
    owner: objType,
    name: found.name,
    sig: found.sig,
    doc: found.doc
  };
}
