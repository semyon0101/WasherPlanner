"""Figures derived from blind predictions; no annotations are loaded."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def plot(out,t,x,breaks,rows,spectra):
    from .vibration import N, power

    def values(k):
        return np.array([r.get(k,np.nan) for r in rows])

    def save(fig,name):
        fig.tight_layout()
        fig.savefig(out/name,dpi=150)
        plt.close(fig)

    fig,axes=plt.subplots(3,1,figsize=(13,6),sharex=True)
    for ax,v,label in zip(axes,x.T,"XYZ"):
        ax.plot(np.insert(t,breaks+1,np.nan),np.insert(v,breaks+1,np.nan),lw=.35)
        ax.set_ylabel(label+", g")
    axes[-1].set_xlabel("Время эксперимента, с")
    save(fig,"axes.png")
    center=values("center_s")
    fig,axes=plt.subplots(5,1,figsize=(14,11),sharex=True)
    axes[0].semilogy(center,values("rms_g"),lw=.8)
    axes[0].set_ylabel("RMS, g")
    grid=np.arange(N//2+1)*100/N
    matrix=np.full_like(spectra,np.nan)
    for j,r in enumerate(rows):
        if r["valid"]:
            matrix[j]=np.interp(grid,grid*r["rate_hz"]/100,spectra[j],right=np.nan)
    plt.imsave(out/"spectrum.png",10*np.log10(np.maximum(matrix.T[::-1],1e-16)),vmin=-95,vmax=-20,cmap="viridis")
    from .vibration_html import report
    report(out,rows)
    image=axes[1].pcolormesh(center,grid,10*np.log10(np.maximum(matrix.T,1e-16)),shading="nearest",vmin=-95,vmax=-20)
    axes[1].set_ylabel("Спектр, Гц")
    axes[1].set_title("Сумма мощностей осей, дБ относительно 1 g² на бин • от −95 до −20")
    axes[2].plot(center,values("rpm"),".",ms=1.5)
    axes[2].set_ylabel("об/мин")
    for h in (1,2,3):
        axes[3].plot(center,np.where(np.isfinite(values("rpm")),values(f"h{h}_hz"),np.nan),".",ms=1.5,label=f"H{h}")
    axes[3].legend(ncol=3)
    axes[3].set_ylabel("Гармоники, Гц")
    names=["UNKNOWN","REST","ACTIVE","SPIN"]
    axes[4].step(values("end_s"),[names.index(r["state"]) for r in rows],where="post",lw=.8)
    axes[4].set_yticks(range(4),labels=names)
    axes[4].set_xlabel("Время эксперимента, с")
    save(fig,"cycle.png")
    spin=[r for r in rows if r["state"]=="SPIN" and "rpm" in r]
    if spin:
        median=np.quantile([r["rpm"] for r in spin],.9)
        r=min(spin,key=lambda r:abs(r["rpm"]-median))
        a=np.searchsorted(t,r["start_s"])
        frame=x[a:a+N]
        p=power(frame)
        freq=np.arange(len(p))*r["rate_hz"]/N
        fig,ax=plt.subplots(figsize=(11,4))
        for line,label in zip(p.T,"XYZ"):
            ax.semilogy(freq,line,label=label,lw=.8)
        ax.semilogy(freq,p.sum(axis=1),label="Сумма мощностей")
        for arr,label in [(frame,"|a|"),(frame-frame.mean(axis=0),"|a−среднее|")]:
            ax.semilogy(freq,power(np.linalg.norm(arr,axis=1)[:,None])[:,0],label=label,alpha=.7)
        for h in (1,2,3):
            if f"h{h}_hz" in r:
                ax.axvline(r[f"h{h}_hz"],color="grey",ls=":",lw=1)
        ax.set(xlabel="Гц",ylabel="Мощность в бине, g²",title=f'Окно с центром {r["center_s"]:.1f} с')
        ax.legend(ncol=3)
        save(fig,"harmonics.png")
