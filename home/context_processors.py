from .cart import cart_count
from .constants import INSTAGRAM_URL
from .models import ConfiguracaoHome, Produto
from .views import nome_publico_utilizador, user_pode_repertorio


def site(request):
    user = request.user
    return {
        "instagram_url": INSTAGRAM_URL,
        "cart_count": cart_count(request.session),
        "loja_disponivel": Produto.objects.filter(ativo=True).exists(),
        "config_home": ConfiguracaoHome.get_solo(),
        "pode_repertorio": user_pode_repertorio(user),
        "nome_utilizador": nome_publico_utilizador(user) if user.is_authenticated else "",
    }
