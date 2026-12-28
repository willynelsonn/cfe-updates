from django.urls import path

from . import views

app_name = "pessoal"
urlpatterns = [
    path("", views.FuncionarioListView.as_view(), name="lista"),
    path("novo/", views.FuncionarioCreateView.as_view(), name="novo"),
    path("jornada/", views.JornadaView.as_view(), name="jornada"),
    path("exportar/", views.ExportarView.as_view(), name="exportar"),
    path("importar/", views.ImportarView.as_view(), name="importar"),
    path("<int:pk>/", views.FuncionarioDetailView.as_view(), name="detalhe"),
    path("<int:pk>/editar/", views.FuncionarioUpdateView.as_view(), name="editar"),
    path("<int:pk>/documentos/<slug:doc>/", views.documento, name="documento"),
    path("<int:pk>/mudar-empresa/", views.mudar_empresa, name="mudar_empresa"),
    path("<int:pk>/desligar/", views.DesligamentoView.as_view(), name="desligar"),
    path("<int:pk>/dependentes/novo/", views.DependenteCreateView.as_view(), name="dependente_novo"),
    path("dependentes/<int:pk>/excluir/", views.excluir_dependente, name="dependente_excluir"),
    path("<int:pk>/afastamentos/novo/", views.afastamento_novo, name="afastamento_novo"),
    path("afastamentos/<int:pk>/volta/", views.afastamento_volta, name="afastamento_volta"),
    path("afastamentos/<int:pk>/excluir/", views.afastamento_excluir, name="afastamento_excluir"),
    path("cep/<str:cep>/", views.buscar_cep, name="cep"),
    path("cbo/", views.buscar_cbo, name="cbo"),
    path("cargos/", views.CargoListView.as_view(), name="cargos"),
    path("cargos/<int:pk>/editar/", views.CargoUpdateView.as_view(), name="cargo_editar"),
]
