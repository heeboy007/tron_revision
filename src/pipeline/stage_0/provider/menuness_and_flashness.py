import numpy as np

DUR_NORMAL, DUR_CONSIDER_NON_FLASH, DUR_TAIL_BIAS_REMOVEAL = 0, 1, 2

def st0_phi_bias_cutoff(bn, dur, end: int, D: int) -> np.ndarray:
    """
    Per delegation of the graph: 
    0 = duration observed and ≤ D, (which are the normal and boring ones).
    1 = known to exceed D (or not reclaimed by the window end although it started at or before end − D), 
    2 = starts after end − D (not evaluable).
    """
    assert D >= 1, "D(delay) must be a positive number of blocks"
    assert bn.shape == dur.shape
    assert bn.size == 0 or bn.max() <= end, "end must be the last block of the window (a delegation starts after it)"

    tail = bn > end - D # the event is in (end - D, end]
    above_or_unknown = ~tail & ((dur == -1) | (dur > D))

    #return flag
    return np.where(tail, 
            DUR_TAIL_BIAS_REMOVEAL, 
            np.where(above_or_unknown,
                DUR_CONSIDER_NON_FLASH, 
                DUR_NORMAL
            )
        ).astype(np.int8)

def st0_menuness_flashness_population(
        event_providers: np.ndarray, 
        dur: np.ndarray, 
        status: np.ndarray, 
        flash_max=100, 
        exp_bin_sizes=[0.02, 0.05, 0.10], 
        menu_block_number_locations=[]):
    """
    menuness with the delegations of status 1 (duration known to exceed D) counted: 
    in φ they are in the denominator and not flash; 
    in μ they are non-flash delegations (in m and in the denominator) that fall in no menu bin ("other"). 
    Status-2 (tail) delegations are left out. 
    The bins, the top-k ranking (ties to the shorter bin) and the ±1 neighbours are those of menuness, 
    computed from the status-0 non-flash durations. 
    With no status-1 delegation the result equals menuness on the status-0 ones.
    """
    assert event_providers.shape == dur.shape == status.shape and flash_max >= 1

    is_not_tail_bias = status != DUR_TAIL_BIAS_REMOVEAL
    event_providers, dur, status = event_providers[is_not_tail_bias], dur[is_not_tail_bias], status[is_not_tail_bias]

    # does normal ones all has a sane value, above 0?
    is_normal = status == DUR_NORMAL
    assert not (dur[is_normal] == -1).any() and (dur[is_normal] >= 0).all()

    provider_ids, provider_inv = np.unique(event_providers, return_inverse=True)
    P = len(provider_ids)

    is_flash = is_normal & (dur < flash_max) # status 1 is never flash (D >= flash_max)
    is_not_flash = ~is_flash # non-flash: status-0 non-flash and every status 1

    #flashness
    provider_events = np.bincount(provider_inv, minlength=P) # status 0 + status 1

    #phi is easy, since it's just a share of flash-type contracts
    phi_population = np.bincount(provider_inv, weights=is_flash, minlength=P) / provider_events
    m = np.bincount(provider_inv, weights=is_not_flash, minlength=P).astype(np.int64)

    # just using is_flash, another comparison will use computing power than just inversing
    is_not_flash_verified = is_normal & ~is_flash # binned durations (status 0 only)
    covered = np.zeros(P)

    if is_not_flash_verified.any(): #exists?
        mu_populations = {}
        
        for bin_size in exp_bin_sizes:
            b = np.floor(np.log(dur[is_not_flash_verified].astype(np.int64)) / np.log1p(bin_size)).astype(np.int64)
            b = b - b.min() + 1  # minmax to [1, range]
            boundary = int(b.max()) + 2 # boundary

            key = provider_inv[is_not_flash_verified].astype(np.int64) * boundary + b
            uk, c = np.unique(key, return_counts=True)
            prov = uk // boundary
            #bins = uk % boundary
            #order = np.lexsort((bins, -c, prov))
            #prov_sorted = prov[order]
            #first = np.searchsorted(prov_sorted, np.arange(P))
            #rank = np.arange(len(order)) - first[prov_sorted]
            #top_keys = uk[order][rank < k]
            
            menu_keys = np.unique(np.concatenate([top_keys - 1, top_keys, top_keys + 1]))

            in_menu = np.isin(uk, menu_keys, assume_unique=True)
            covered = np.bincount(prov, weights=c * in_menu, minlength=P)
    
            with np.errstate(invalid="ignore", divide="ignore"):
                mu_population = covered / m

            mu_populations[f"mu_population_bin_{bin_size}"] = mu_population
        

    # we don't remove them just now, remove them later if we need more filterations, m is already recorded for that.
    #mu_population[m < min_n] = np.nan

    return {
        "provider_ids": provider_ids, 
        "provider_events": provider_events, 
        "phi_population": phi_population, 
        "provider_mu_events": m, 
        **mu_populations
    }

def effect_menu_ratio_right_cutoff(
        graph, 
        end: int, 
        d_phi: int = 100, 
        d_mu: int = 30_600,
        **kwargs):
    """φ_P with margin d_phi, μ_P and m with margin d_mu (kwargs: flash_max, rho, k, min_n as in menu_ratio).
    
    delegations whose duration is known to exceed D (status 1) stay in the denominators — non-flash in φ,
    "other" (no menu bin) in μ and m (menuness_with_above). 

    Returns the MenuRatio of all providers with at least one usable delegation under either margin; n_paired / phi come from the d_phi run,
    m / mu from the d_mu run (NaN or 0 where a provider has nothing usable in that run)."""
    src = np.asarray(graph["src"])
    dur = np.asarray(graph["dur"], np.float64)
    out = {}
    for name, D in (("phi", d_phi), ("mu", d_mu)):
        st = st0_phi_bias_cutoff(graph, end, D)
        out[name] = st0_mu_and_phi(src, dur, st, **kwargs) if (st != DUR_TAIL).any() else None

    a, b = out["phi"], out["mu"]
    ids = np.union1d(a["id"] if a is not None else np.empty(0, src.dtype), b["id"] if b is not None else np.empty(0, src.dtype))
    res = {"id": ids, "n_paired": np.zeros(ids.size, np.int64), "phi": np.full(ids.size, np.nan),
           "m": np.zeros(ids.size, np.int64), "mu": np.full(ids.size, np.nan)}
    if a is not None:
        i = np.searchsorted(ids, a["id"]); res["n_paired"][i] = a["n_paired"]; res["phi"][i] = a["phi"]
    if b is not None:
        i = np.searchsorted(ids, b["id"]); res["m"][i] = b["m"]; res["mu"][i] = b["mu"]
    return res