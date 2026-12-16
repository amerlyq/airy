"""Register Ranger sort keys backed by the shared ``fmops.sorting`` algorithms."""

from __future__ import annotations

import os

from ranger.container.directory import Directory
from ranger.container.fsobject import FileSystemObject
from fmops import sorting as _sorting_core


# Birth time
_statx = _sorting_core.statx
_buf = _sorting_core._stat_buffer


def sort_by_birthtime(file_obj):
    # Return cached value if already computed for this FileSystemObject
    if not hasattr(file_obj, "_btime"):
        mtime = file_obj.stat.st_mtime if file_obj.stat else 0
        file_obj._btime = _sorting_core.birth_time(
            file_obj.path, mtime, statx_fn=_statx, output=_buf
        )
    return -file_obj._btime


Directory.sort_dict["birthtime"] = sort_by_birthtime


# Name and change-time keys
Directory.sort_dict["from_end"] = lambda x: _sorting_core.reverse_name(x.relative_path)
Directory.sort_dict["name_len"] = lambda x: _sorting_core.name_length(x.relative_path)


def lctime_sort(x):
    return _sorting_core.change_time(x.path, lstat=os.lstat)


Directory.sort_dict["lctime"] = lctime_sort


# TODO:ALSO:(o,|o.): use rest/tail after _any_ punct symbol
# THINK: how to sort mixed dir with both "a-b" and "b" -- mix or separate
#   t = nm(x).rpartition('-');


def sort_suffix(x: FileSystemObject, s: str, longest: bool = False) -> str:
    return _sorting_core.suffix_key(x.relative_path, s, longest)


Directory.sort_dict["suffix--"] = lambda x: sort_suffix(x, "-", longest=True)
Directory.sort_dict["suffix-"] = lambda x: sort_suffix(x, "-", longest=False)
Directory.sort_dict["suffix__"] = lambda x: sort_suffix(x, "_", longest=True)
Directory.sort_dict["suffix_"] = lambda x: sort_suffix(x, "_", longest=False)

# from subprocess import check_output
# def sort_dir_size(path):
#     cmd = ('du -bs' + path).split()
#     return check_output(cmd).decode('utf-8').rstrip().split()[1]
# Directory.sort_dict['dir_size'] = sort_dir_size
