from src.util.json_as_config import read_json

from pipeline.stage_0.provider.st0_p1_cache_duration import cache_window, cache_window_lagged

def prepare_experiment_1():
    """
    This experiment establishes two things.
    One, is pre-determined possible menu block durations,
    Two, is data-driven menu block durations.
    And we intend to use only the set of intersections of these two, 
    so we can say these durations, are not randomly choosed, or data-biased.
    While establishing sanity, we can also anticipate unusual delegation preiods have more information.
    """
    # the part we pretermine menu blocks is just writing down possilbilties by hand
    # and manually got from tronenergy.market, tronsave.io
    hurisitc_menu_choice = [
        (10 * 60) // 3,             # (10 minutes * 60 seconds) // (3 block per second) 10 minutes
        (15 * 60) // 3,             # (15 minutes * 60 seconds) // (3 block per second) 15 minutes
        (30 * 60) // 3,             # (30 minutes * 60 seconds) // (3 block per second) 30 minutes
        (60 * 60) // 3,             # (60 minutes * 60 seconds) // (3 block per second) 1 hour
        (3 * 60 * 60) // 3,         # 3 hours
        (6 * 60 * 60) // 3,         # 6 hours
        (12 * 60 * 60) // 3,        # 12 hours
        (24 * 60 * 60) // 3,        # 1 day
        (2 * 24 * 60 * 60) // 3,    # 2 days
        (3 * 24 * 60 * 60) // 3     # 3 days
    ]
    # And these are pre-dertimined ruleset to select some of the above as "menu", as follows.
    # We calculate 

if __name__ == "__main__":
    print("[stage_0] --- Generating Provider Cache ---")
    conf = read_json("pipeline/stage_0_dataset/frozen_config.json")
    print(conf)

    p_start, p_end = conf["prepare_start"], conf["p_end"]
