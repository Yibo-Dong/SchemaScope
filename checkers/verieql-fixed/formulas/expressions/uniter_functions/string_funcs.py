from formulas import register_formula
from formulas.expressions.uniter_functions.base_function import FUninterpretedFunction


@register_formula('trim')
class FTrim(FUninterpretedFunction):
    def __init__(self):
        super(FTrim, self).__init__(operands=['TRIM'])


@register_formula('substring')
class FSubstring(FUninterpretedFunction):
    def __init__(self, *params):
        super(FSubstring, self).__init__(operands=['SUBSTRING', *params])


@register_formula('replace')
class FReplace(FUninterpretedFunction):
    def __init__(self, *params):
        super(FReplace, self).__init__(operands=['REPLACE', *params])


@register_formula('left')
class FLeft(FUninterpretedFunction):
    def __init__(self, *params):
        super(FLeft, self).__init__(operands=['LEFT', *params])


@register_formula('string_scalar')
class FStringScalar(FUninterpretedFunction):
    def __init__(self, func_name, *params):
        super(FStringScalar, self).__init__(operands=[str(func_name).upper(), *params])
