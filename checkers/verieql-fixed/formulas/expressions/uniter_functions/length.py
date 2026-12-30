from formulas import register_formula
from formulas.expressions.uniter_functions.base_function import FUninterpretedFunction


@register_formula('length')
class FLength(FUninterpretedFunction):
    def __init__(self):
        super(FLength, self).__init__(operands=['LENGTH'])
