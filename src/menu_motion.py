"""Short, interruptible transitions on existing Tk widgets."""
from time import perf_counter

DURATION = 0.2


def tween(widget, paint):
    """Run one eased animation per widget, using elapsed time rather than frames."""
    if not hasattr(widget, '_motion_job'):
        widget._motion_job = None
        def cancel(event):
            if event.widget is widget and widget._motion_job is not None:
                widget.after_cancel(widget._motion_job)
                widget._motion_job = None
        widget.bind('<Destroy>', cancel, add='+')
    if widget._motion_job is not None:
        widget.after_cancel(widget._motion_job)
    started = perf_counter()

    def tick():
        widget._motion_job = None
        t = min(1, (perf_counter() - started) / DURATION)
        paint(1 - (1 - t)**3)
        if t < 1:
            widget._motion_job = widget.after(max(1, min(12, round((1-t)*DURATION*1000))), tick)
    tick()


def tint(widget, **colors):
    """Reverse a hover transition from its current shade."""
    def rgb(color):
        return tuple(v//257 for v in widget.winfo_rgb(color))
    endpoints = {key:(rgb(widget[key]),rgb(color)) for key,color in colors.items()}
    def paint(progress):
        values = {}
        for key,(start,end) in endpoints.items():
            values[key] = '#'+''.join(f'{round(a+(b-a)*progress):02x}' for a,b in zip(start,end))
        widget.configure(**values)
    tween(widget, paint)
