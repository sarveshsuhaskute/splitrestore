def get(name):
    from .private import PrivateDeployment
    from .public import PublicDeployment
    return {"public": PublicDeployment, "private": PrivateDeployment}[name]()
