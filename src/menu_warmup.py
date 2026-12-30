"""One short-lived, read-only preparation job per lobby. Tk stays on the UI thread."""
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from catalog import Resources
from goh_ui import Skin


def prepare(kind,root,mods,files,size):
    if kind=='Continue':
        from game_backdrop import backdrop
        backdrop(root,'saves',*size)
        return
    if kind=='Build Army':
        from planner import warm_builder
        warm_builder(files.layers[0])
        files=copy(files)
        files.archives={}
    else:
        files=Resources(root,mods,menu='create')
    skin=Skin(files)
    try:
        if kind=='Build Army':
            skin.capture('Army_Preparation (2)')
            skin.asset('pages/main/1video_bkg.dds')
            files.names()
        else:
            from campaign_dialog import CreationView,settings
            files.initial_settings=settings(files)
            files.initial_view=CreationView(files)
        return skin
    except Exception:
        skin.close()
        raise


def discard(future):
    if not future.cancelled() and not future.exception():
        skin=future.result()
        if skin:
            skin.files.close()
            skin.close()


def clear(app):
    job=app.__dict__.pop('warm_job',None)
    if job:
        _,future,expiry=job
        app.after_cancel(expiry)
        future.cancel()
        future.add_done_callback(discard)


def take(app,key):
    job=app.__dict__.get('warm_job')
    if not job:
        return None
    old,future,expiry=job
    if old!=key or not future.done() or future.exception():
        clear(app)
        return None
    del app.warm_job
    app.after_cancel(expiry)
    return future.result()


def bind(app,control,kind,invoke):
    if kind not in ('Build Army','Continue','New campaign'):
        return
    def start():
        control.warm_timer=None
        if app.__dict__.get('opening_campaign') or app.round_id or app.planner or app.campaign_page or not app.art_root:
            return
        mods=None
        if kind=='New campaign':
            from operation import campaign_mods
            profile=app.profile.get() or next(iter(app.profiles),None)
            if not profile:
                return
            try:
                mods=campaign_mods(app.home_path,profile,app.art_root)
            except (ValueError,OSError):
                return
        files=app.resources if kind=='Build Army' else None
        if kind=='Build Army' and not files:
            return
        factor=min(app.winfo_width()/900,app.winfo_height()/640)
        size=round(900*factor),round(640*factor)
        key=(kind,id(files) if files else mods)
        if app.__dict__.get('warm_job',(None,))[0]==key:
            return
        clear(app)
        pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='Menu preparation')
        future=pool.submit(prepare,kind,app.art_root,mods,files,size)
        pool.shutdown(wait=False)
        app.warm_job=key,future,app.after(8000,lambda:clear(app))
    if kind=='New campaign':
        # A quick click can arrive before the hover delay or while indexing.
        # Reuse the same job and let Tk keep painting until it completes.
        def launch():
            leave(None)
            start()
            job=app.__dict__.get('warm_job')
            if not job or job[0][0]!=kind:
                invoke()
                return
            app.opening_campaign=control
            control.configure(state='disabled',cursor='watch')
            def finish():
                if app.__dict__.get('warm_job') is not job:
                    app.opening_campaign=None
                    control.configure(state='normal',cursor='hand2')
                    return
                if not job[1].done():
                    control.after(8,finish)
                    return
                app.opening_campaign=None
                control.configure(state='normal',cursor='hand2')
                invoke()
            finish()
        control.configure(command=launch)
    def leave(event):
        if event and event.type.name=='Destroy' and app.__dict__.get('opening_campaign') is control:
            app.opening_campaign=None
        if getattr(control,'warm_timer',None):
            control.after_cancel(control.warm_timer)
            control.warm_timer=None
    def enter(event):
        leave(event)
        control.warm_timer=control.after(45 if kind=='New campaign' else 100,start)
    control.bind('<Enter>',enter,add='+')
    control.bind('<Leave>',leave,add='+')
    control.bind('<Destroy>',leave,add='+')
