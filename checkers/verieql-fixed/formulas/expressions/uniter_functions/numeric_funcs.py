from formulas import register_formula
from formulas.expressions.uniter_functions.base_function import FUninterpretedFunction


@register_formula('floor')
class FFloor(FUninterpretedFunction):
    def __init__(self):
        super(FFloor, self).__init__(operands=['FLOOR'])


@register_formula('ceil')
class FCeil(FUninterpretedFunction):
    def __init__(self):
        super(FCeil, self).__init__(operands=['CEIL'])


@register_formula('sqrt')
class FSqrt(FUninterpretedFunction):
    def __init__(self):
        super(FSqrt, self).__init__(operands=['SQRT'])


@register_formula('log')
class FLog(FUninterpretedFunction):
    def __init__(self, *params):
        super(FLog, self).__init__(operands=['LOG', *params])


@register_formula('numeric_scalar')
class FNumericScalar(FUninterpretedFunction):
    def __init__(self, func_name, *params):
        super(FNumericScalar, self).__init__(operands=[str(func_name).upper(), *params])
