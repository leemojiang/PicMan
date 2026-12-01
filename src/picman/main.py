from typer import Typer

from picman.filter_commands import filter_app
from picman.group_photos import group_photos
from picman.organize_by_date import organize_photos_by_date
from picman.organize_by_filetype import organize_photos_by_filetype
from picman.organize_by_rating import organize_by_rating
from picman.select_photos import select_photos


app = Typer(no_args_is_help=True)

app.command("date", help="按日期整理照片")(organize_photos_by_date)
app.command("type", help="把文件中的视频以及字幕移动到文件夹")(
    organize_photos_by_filetype
)
app.command("rate", help="按照打分等级整理照片")(organize_by_rating)
app.command("group", help="将拍摄时间和画面接近的照片整理成 Bridge 堆栈")(group_photos)
app.command("select", help="把目录初筛结果写入可恢复的本地 filter 文件")(select_photos)
app.add_typer(filter_app, name="filter")
