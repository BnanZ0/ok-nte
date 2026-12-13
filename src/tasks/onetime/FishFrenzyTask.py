from src.Labels import Labels
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.ui.icons import task_icon


class FishFrenzyTask(NTEOneTimeTask, BaseNTETask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.group_name = "活动"
        self.group_icon = task_icon("activity")
        self.name = "渔获大作战"
        self.description = "只刷等级不自动卖鱼, 在可进行NPC交互的位置启动任务"
        self.icon = task_icon("fish")

    def run(self):
        super().run()
        if self.find_interac():
            self.send_interac()
        while True:
            box = self.box_of_screen(0.905, 0.807, 0.983, 0.927)
            if self.find_confirm(box=box):
                self.wait_click_confirm(range=box)
            if self.find_one(Labels.fish_frenzy_e):
                self.send_key("e")
            elif self.find_one(Labels.fish_frenzy_w):
                self.send_key("w")
            elif self.find_one(Labels.fish_frenzy_bucket):
                self.send_key("q")
            else:
                self.click(0.5, 0.9, after_sleep=0.2)
                continue
            self.sleep(0.1)
            self.click(0.5, 0.38, after_sleep=0.1)
