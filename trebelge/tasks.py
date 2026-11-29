from trebelge import api


def every_day_at_02_38():
    # No GİB user-list file on the site: nothing to update (an integrator may keep the flags).
    if api.user_list_path():
        api.update_parties_from_user_list()
