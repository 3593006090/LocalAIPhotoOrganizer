"""Read-only synthetic baseline, run with PYTHONPATH=src."""
import numpy as np
from organizer.subjects import rank

if __name__ == "__main__":
    data = np.random.default_rng(42).normal(size=(1024, 768))
    for count in (1, 3):
        print(count, [v for v, _, _ in rank(((i,i,0,x) for i,x in enumerate(data[3:],3)),
                                           data[:count])[:5]])
