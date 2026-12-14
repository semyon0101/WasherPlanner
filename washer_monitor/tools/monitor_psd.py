"""Compare PSD estimates on physical units, using the retrospective study tables."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

out=Path('results/prototype')
fig,plots=plt.subplots(1,2,sharey=True,figsize=(11,4))
for ax,label in zip(plots,('800','1000')):
    with (out/f'psd-{label}.csv').open() as f:
        rows=list(csv.DictReader(f))
    for group in ('washing','rinsing','spin_period'):
        rr=[r for r in rows if r['cohort']==group]
        ax.semilogy([float(r['hz']) for r in rr],[float(r['psd_g2_per_hz']) for r in rr],label=group)
    ax.set(title=f'Beko · {label} об/мин (уставка)',xlabel='Частота, Гц',xlim=(0,50))
    ax.legend()
plots[0].set_ylabel('Средняя PSD суммы осей, g²/Гц')
fig.tight_layout()
fig.savefig(out/'psd.png',dpi=150)
