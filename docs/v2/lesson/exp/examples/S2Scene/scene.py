from edscene import *


class S2Scene(EdScene):
    def construct(self):
        firm = label_box("Buyout firm", color=GOLD)
        company = label_box("Company", color=TEAL)
        banks = label_box("Banks", color=BLUE)
        seller = label_box("Seller")
        VGroup(firm, banks).arrange(DOWN, buff=1.6)
        parties = VGroup(VGroup(firm, banks), company, seller).arrange(RIGHT, buff=2.2)
        to_region(parties, "center")
        pay = Arrow(company.get_right(), seller.get_left(), buff=0.15, color=GREY_B)
        pay_label = arrow_label(pay, "$100M")
        equity_in = Arrow(firm.get_right(), company.get_left(), buff=0.15, color=GOLD)
        equity_label = arrow_label(equity_in, "$30M", color=GOLD)
        debt_in = Arrow(banks.get_right(), company.get_left(), buff=0.15, color=BLUE)
        debt_label = arrow_label(debt_in, "$70M loan", color=BLUE, side=RIGHT)

        with self.beat("s2b1") as d:
            s = self.sentence(1)
            self.play(FadeIn(company, seller), run_time=0.3 * s)
            self.play(GrowArrow(pay), FadeIn(pay_label), run_time=0.4 * s)
            s = self.sentence(2)
            self.play(FadeIn(firm), GrowArrow(equity_in), FadeIn(equity_label), run_time=0.6 * s)

        with self.beat("s2b2") as d:
            s = self.sentence(1)
            self.play(FadeIn(banks), GrowArrow(debt_in), FadeIn(debt_label), run_time=0.6 * s)
            s = self.sentence(2)
            self.play(Indicate(company, color=HIGHLIGHT), Indicate(debt_label, color=HIGHLIGHT), run_time=0.6 * s)

        # one scale for both stacks: heights proportional to the totals, placed together as one group
        before = stack_bar([("Equity", 30, GOLD), ("Debt", 70, BLUE)], height=2.6, fmt="${:g}M")
        after = stack_bar([("Equity", 110, GOLD), ("Debt", 40, BLUE)], height=2.6 * 150 / 100, fmt="${:g}M")
        to_region(VGroup(before, after).arrange(RIGHT, buff=2.5, aligned_edge=DOWN), "center")

        with self.beat("s2b3") as d:
            s = self.sentence(1)
            self.clear_stage(run_time=0.2 * s)
            self.play(LaggedStart(*[GrowFromEdge(seg, DOWN) for seg in before.segments], lag_ratio=0.5),
                      FadeIn(*before.values, *before.names), run_time=0.5 * s)

        with self.beat("s2b4") as d:
            s = self.sentence(1)
            self.play(GrowFromEdge(after.segments[1], DOWN), FadeIn(after.values[1], after.names[1]),
                      run_time=0.6 * s)
            s = self.sentence(2)
            self.play(GrowFromEdge(after.segments[0], DOWN), FadeIn(after.values[0], after.names[0]),
                      run_time=0.5 * s)
            self.play(Indicate(after.values[0], color=HIGHLIGHT), run_time=0.3 * s)
