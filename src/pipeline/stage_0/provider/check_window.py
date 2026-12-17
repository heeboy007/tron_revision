
def ceil_num(x):
    return -(-x // 1) if isinstance(x, float) else x

def check_if_in_dev_window(window_no, config, is_lagged = False):
    needed = config["warmup_window_block_size"]
    if is_lagged:
        needed += config["lag_window_block_size"]
    start = int(config["dev_start_window_no"] + ceil_num(needed / config["window_block_size"]))
    end = config["dev_end_window_no"]
    return start <= window_no and window_no <= end