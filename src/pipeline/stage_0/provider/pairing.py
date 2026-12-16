import numpy as np

def pair_fifo_arrays(src, dst, amt, bn, is_d, start_bn: int, end_bn: int):
    """FIFO pairing (같은 src, dst, amt 묶음 안에서 시간순).
    입력은 (src, dst, amt, bn, time, tx_id) 순으로 정렬된 배열이다 (is_d: delegate 1 / undelegate -1).
    반환: 창 [start_bn, end_bn] 안 delegate의 (index, u_bn, concurrent).

    d_idx	    int64   오름차순, 그 delegate 사건의 위치(입력 배열 index)
    u_bn	    int64	FIFO pairing으로 연결된 undelegate의 블록 번호. 연결된 undelegate가 없으면 -1
    concurrent	bool	이 delegate가 일어나는 순간 같은 묶음에 아직 회수되지 않은 delegation이 하나 이상 있었는지

    묶음 안 누적합 S에 대해 열린 위임 수 open = S - min(0, 누적 최솟값)이고,
    직전 open > 0인 undelegate만 회수에 성공한다. FIFO이므로 묶음 안 k번째 성공 회수가 k번째 delegate의 짝이다."""
    n = len(src)

    #혹시 모른직한 기저 케이스
    if n == 0:
        return np.empty(0, np.int64), np.empty(0, np.int64), np.empty(0, bool)

    # 묶음 시작 위치와 묶음 번호 (정렬되어 있으므로 인접 원소 비교로 충분)
    start = np.empty(n, bool)

    #인접한 원소의, src가 다른지? dst가 다른지? amt가 다른지? 뭐 하여간에 다른게 하나라도 있으면 true임.
    start[0] = True #당연지사 1번째 원소는 그냥 True
    np.not_equal(src[1:], src[:-1], out=start[1:])
    start[1:] |= dst[1:] != dst[:-1]
    start[1:] |= amt[1:] != amt[:-1]

    #cumsum으로 각 row당 group계산
    g = np.cumsum(start, dtype=np.int64) - 1
    first = np.flatnonzero(start)                     # 묶음 번호 -> 첫 원소 위치

    x = np.asarray(is_d, dtype=np.int64)
    S = np.cumsum(x)
    S -= (S - x)[first][g]                            # 묶음 안의 누적합

    # 묶음별 누적 최솟값: 묶음 번호가 커질수록 큰 값을 빼서 이전 묶음의 최솟값이 섞이지 않게 함
    big = 2 * int(np.abs(S).max()) + 2
    shift = g * big
    runmin = np.minimum.accumulate(S - shift)
    runmin += shift
    np.minimum(runmin, 0, out=runmin)
    S -= runmin                                       # S는 이제 open_after
    open_before = np.empty(n, np.int64)
    open_before[0] = 0
    open_before[1:] = S[:-1]
    open_before[start] = 0

    d_idx = np.flatnonzero(x == 1)
    u_idx = np.flatnonzero((x == -1) & (open_before > 0))   # 성공한 회수만
    del shift, runmin, S, start, x

    # 묶음 안 순번: 정렬된 묶음 번호에서 그 묶음이 처음 나온 위치를 뺀다
    def rank_in_group(idx):
        gi = g[idx]
        return gi, np.arange(idx.size) - np.searchsorted(gi, gi)

    dg, dk = rank_in_group(d_idx)
    in_window = (bn[d_idx] >= start_bn) & (bn[d_idx] <= end_bn)
    d_idx, dg, dk = d_idx[in_window], dg[in_window], dk[in_window]
    concurrent = open_before[d_idx] > 0
    del open_before

    ug, uk = rank_in_group(u_idx)
    del g
    # (묶음 번호, 순번)이 같은 성공 회수를 찾는다. 두 키 모두 정렬되어 있다.
    ukey = ug * (n + 1) + uk
    dkey = dg * (n + 1) + dk
    u_bn = np.full(d_idx.size, -1, np.int64)
    if ukey.size:
        pos = np.minimum(np.searchsorted(ukey, dkey), ukey.size - 1)
        hit = ukey[pos] == dkey
        u_bn[hit] = np.asarray(bn)[u_idx[pos[hit]]]
    return d_idx, u_bn, concurrent