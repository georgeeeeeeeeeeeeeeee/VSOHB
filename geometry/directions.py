# geometry/directions.py
import numpy as np

def norm(v):
    n = np.linalg.norm(v)
    return v if n == 0 else v / n


def traverse_direction(df, i):
    if i == 0:
        v = df.loc[1, ["X-Koordinate", "Y-Koordinate"]].values - \
            df.loc[0, ["X-Koordinate", "Y-Koordinate"]].values
    elif i == len(df) - 1:
        v = df.loc[i, ["X-Koordinate", "Y-Koordinate"]].values - \
            df.loc[i - 1, ["X-Koordinate", "Y-Koordinate"]].values
    else:
        v1 = df.loc[i, ["X-Koordinate", "Y-Koordinate"]].values - \
             df.loc[i - 1, ["X-Koordinate", "Y-Koordinate"]].values
        v2 = df.loc[i + 1, ["X-Koordinate", "Y-Koordinate"]].values - \
             df.loc[i, ["X-Koordinate", "Y-Koordinate"]].values
        v = norm(v1) + norm(v2)

    v = norm(np.append(v, 0))
    return norm(np.array([-v[1], v[0], 0]))
